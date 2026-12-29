"""Training code for `arxiv_net`: pairwise ranking with BPR (Bayesian Personalized Ranking).

Idea: we never know an absolute "score" for a paper, only that the user preferred some papers
over others. Each paper gets an action level (Like > Save > Click > Ignore > Hidden, see `W`),
and the model is trained so that for every pair (hi, lo) with level(hi) > level(lo),
score(hi) > score(lo). Pairs whose levels are further apart (e.g. Like vs Hidden) get more weight.

The SPECTER2 encoder is frozen, so its embeddings are precomputed once per paper (and cached in
the database by `ranker.py`); training only updates the author embeddings and the MLP head.
That makes a full retrain from scratch take seconds on CPU.
"""
import random
from dataclasses import dataclass

import torch
import torch.nn as nn
import torch.nn.functional as F

from .network import arxiv_net

# Preference level for each kind of feedback. Pair weights are differences between levels.
W = {"Hidden": -1, "Ignore": 0, "Click": 1, "Save": 2, "Like": 3}


def pair_weight(hi_action, lo_action):
    """Weight of a training pair: how much more the user preferred `hi` over `lo`.

    Args:
        hi_action (str): Type of action that is considered higher in preference (e.g., "Save").
        lo_action (str): Type of action that is considered lower in preference (e.g., "Click").

    Returns:
        int: The weight of the pair, which is positive by construction
    """
    return W[hi_action] - W[lo_action]


def action_level(paper: dict) -> str:
    """Map a paper's current state (from the database) to a key of `W`.

    Uses the strongest signal: a liked paper counts as "Like" even if it was also clicked.
    "Hidden" outranks "Click" because opening a paper and then hiding it means "not for me".
    Papers that were shown but never touched are "Ignore".
    """
    if paper["liked"]:
        return "Like"
    if paper["saved"]:
        return "Save"
    if paper["hidden"]:
        return "Hidden"
    if paper["click_count"] > 0:
        return "Click"
    return "Ignore"


@dataclass
class PairBatch:
    """A minibatch of (preferred, less-preferred) paper pairs.

    spec_* are precomputed SPECTER2 embeddings (B, 768); papers_* are the matching paper dicts,
    which the model reads author names from. No author mask is needed: `AuthorEmbedding` uses an
    EmbeddingBag, which handles a different number of authors per paper on its own.
    """
    papers_hi: list[dict]
    spec_hi: torch.Tensor
    papers_lo: list[dict]
    spec_lo: torch.Tensor
    weight: torch.Tensor   # (B,) pair weights from `pair_weight`


def build_pairs(levels: list[str], max_pairs_per_level_pair: int = 5000,
                rng: random.Random | None = None) -> list[tuple[int, int, float]]:
    """All (hi_index, lo_index, weight) pairs where level[hi] > level[lo].

    "Ignore" papers usually vastly outnumber everything else, so for each combination of
    levels (e.g. Like vs Ignore) at most `max_pairs_per_level_pair` pairs are sampled.
    """
    rng = rng or random.Random(0)
    by_level: dict[str, list[int]] = {}
    for i, level in enumerate(levels):
        by_level.setdefault(level, []).append(i)

    pairs = []
    ordered = sorted(by_level, key=W.get, reverse=True)
    for a, hi_level in enumerate(ordered):
        for lo_level in ordered[a + 1:]:
            his, los = by_level[hi_level], by_level[lo_level]
            weight = float(pair_weight(hi_level, lo_level))
            n = len(his) * len(los)
            if n <= max_pairs_per_level_pair:
                pairs.extend((h, l, weight) for h in his for l in los)
            else:
                # Sample distinct pairs by their flat index into the (his x los) grid
                for k in rng.sample(range(n), max_pairs_per_level_pair):
                    pairs.append((his[k // len(los)], los[k % len(los)], weight))
    return pairs


def make_batch(chunk: list[tuple[int, int, float]], papers: list[dict],
               embeddings: torch.Tensor) -> PairBatch:
    hi = [h for h, _, _ in chunk]
    lo = [l for _, l, _ in chunk]
    return PairBatch(
        papers_hi=[papers[i] for i in hi],
        spec_hi=embeddings[hi],
        papers_lo=[papers[i] for i in lo],
        spec_lo=embeddings[lo],
        weight=torch.tensor([w for _, _, w in chunk], dtype=torch.float32),
    )


def bpr_loss(model: arxiv_net, batch: PairBatch, l2_author: float = 1e-4) -> torch.Tensor:
    """Calculates the BPR Opt loss based on arxiv:1205.2618.

    loss = mean( weight * -log(sigmoid(score_hi - score_lo)) ) + l2_author * ||author embeddings||^2

    Args:
        model (arxiv_net): The ranking network.
        batch (PairBatch): Pairs of (preferred, less-preferred) papers with weights.
        l2_author (float, optional): L2 penalty on the author embedding table. Keeps rarely-seen
            authors near zero, so one liked paper doesn't make an author dominate. Defaults to 1e-4.

    Returns:
        torch.Tensor: Scalar loss.
    """
    s_hi = model(batch.papers_hi, batch.spec_hi)
    s_lo = model(batch.papers_lo, batch.spec_lo)
    loss = (batch.weight * -F.logsigmoid(s_hi - s_lo)).mean()
    if l2_author and model.authors is not None:
        loss = loss + l2_author * model.authors.bag.weight.pow(2).sum()
    return loss


def reset_trainable(model: arxiv_net, seed: int = 0) -> None:
    """Re-initialize the head and author embeddings (the frozen encoder is untouched).

    Each retrain starts from scratch on the full interaction history, so the result depends
    only on the data, not on the order past trainings happened in.
    """
    torch.manual_seed(seed)
    for module in model.head.modules():
        if module is not model.head and hasattr(module, "reset_parameters"):
            module.reset_parameters()
    if model.authors is not None:
        nn.init.normal_(model.authors.bag.weight, std=0.02)


@torch.no_grad()
def pair_accuracy(model: arxiv_net, pairs, papers, embeddings) -> float:
    """Fraction of pairs the model orders correctly (score_hi > score_lo). 0.5 = random."""
    if not pairs:
        return float("nan")
    model.eval()
    scores = model(papers, embeddings)
    correct = sum(1 for h, l, _ in pairs if scores[h] > scores[l])
    return correct / len(pairs)


def train(model: arxiv_net, papers: list[dict], embeddings: torch.Tensor, levels: list[str], *,
          epochs: int = 30, batch_size: int = 128, lr: float = 1e-3, weight_decay: float = 1e-4,
          l2_author: float = 1e-4, max_pairs_per_level_pair: int = 5000, seed: int = 0) -> dict:
    """Train `model` in place with BPR on pairs built from `levels`.

    Args:
        papers:     paper dicts (need "authors")
        embeddings: (N, 768) precomputed SPECTER2 embeddings, same order as `papers`
        levels:     action level per paper (keys of `W`), same order as `papers`

    Returns:
        dict of training stats (pair count, initial/final loss, pair accuracy).
    Raises:
        ValueError if there are no pairs (all papers have the same level).
    """
    rng = random.Random(seed)
    torch.manual_seed(seed)
    pairs = build_pairs(levels, max_pairs_per_level_pair, rng)
    if not pairs:
        raise ValueError("Need papers with at least two different action levels to train.")

    # Weight decay on the MLP head only; author embeddings are regularized by `l2_author`.
    head_params = [p for p in model.head.parameters() if p.requires_grad]
    author_params = [p for p in model.authors.parameters()] if model.authors is not None else []
    optimizer = torch.optim.AdamW([
        {"params": head_params, "weight_decay": weight_decay},
        {"params": author_params, "weight_decay": 0.0},
    ], lr=lr)

    epoch_losses = []
    model.train()
    for _ in range(epochs):
        rng.shuffle(pairs)
        total = 0.0
        for start in range(0, len(pairs), batch_size):
            chunk = pairs[start:start + batch_size]
            loss = bpr_loss(model, make_batch(chunk, papers, embeddings), l2_author)
            optimizer.zero_grad()
            loss.backward()
            optimizer.step()
            total += loss.item() * len(chunk)
        epoch_losses.append(total / len(pairs))
    model.eval()

    return {
        "num_pairs": len(pairs),
        "epochs": epochs,
        "initial_loss": epoch_losses[0],
        "final_loss": epoch_losses[-1],
        "pair_accuracy": pair_accuracy(model, pairs, papers, embeddings),
    }
