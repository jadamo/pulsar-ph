import zlib

import torch
import torch.nn as nn
from transformers import AutoTokenizer
from adapters import AutoAdapterModel


SPECTER2_BASE = "allenai/specter2_base"
SPECTER2_ADAPTER = "allenai/specter2"  # "proximity" adapter: tuned for paper-to-paper similarity


class PaperEncoder(nn.Module):
    """Pretrained SPECTER2 encoder: list of papers -> (N, 768) text embeddings.

    Follows the SPECTER2 recipe: input is "title [SEP] abstract", the embedding is the
    final hidden state of the [CLS] token (position 0). SPECTER2 was trained on title +
    abstract only, so authors are handled separately (see AuthorEmbedding).

    Variable length is handled by the tokenizer: padding=True pads each chunk to its
    longest paper and returns an attention_mask, which the model uses to ignore padding.

    Args:
        trainable:  "none"    - fully frozen (default; best with little feedback data)
                    "adapter" - train only the SPECTER2 adapter (~1M params), base stays frozen
                    "all"     - fine-tune everything (~111M params; needs lots of data)
        max_len:    token budget per paper; longer abstracts are truncated from the end
        batch_size: papers per encoder pass, bounds memory when ranking a full day
    """

    def __init__(self, trainable: str = "none", base_name: str = SPECTER2_BASE,
                 adapter_name: str = SPECTER2_ADAPTER, max_len: int = 512, batch_size: int = 32):
        super().__init__()
        if trainable not in ("none", "adapter", "all"):
            raise ValueError(f"trainable must be 'none', 'adapter' or 'all', got {trainable!r}")
        if trainable in ["adapter", "all"]:
            raise NotImplementedError("training SPECTER2 is not yet supported; use trainable='none'")
        
        self.trainable = trainable
        self.max_len = max_len
        self.batch_size = batch_size

        self.tokenizer = AutoTokenizer.from_pretrained(base_name)
        self.model = AutoAdapterModel.from_pretrained(base_name)
        self.adapter = self.model.load_adapter(adapter_name, source="hf", load_as="specter2", set_active=True)
        self.dim = self.model.config.hidden_size  # 768

        if trainable == "none":
            self.model.requires_grad_(False)
        elif trainable == "adapter":
            self.model.train_adapter(self.adapter)  # freezes base weights, unfreezes the adapter

        if trainable == "none":
            self.model.eval()

    def train(self, mode: bool = True):
        super().train(mode)
        if self.trainable == "none":
            self.model.eval()  # a frozen encoder should never apply dropout
        return self

    def to_text(self, paper: dict) -> str:
        return paper["title"] + self.tokenizer.sep_token + paper["abstract"]

    def forward(self, papers: list[dict]) -> torch.Tensor:
        device = next(self.model.parameters()).device
        texts = [self.to_text(p) for p in papers]
        chunks = []
        with torch.set_grad_enabled(self.trainable != "none" and torch.is_grad_enabled()):
            for i in range(0, len(texts), self.batch_size):
                batch = self.tokenizer(
                    texts[i:i + self.batch_size],
                    padding=True, truncation=True, max_length=self.max_len,  # max_length must be explicit:
                    return_tensors="pt", return_token_type_ids=False,       # tokenizer's default is ~1e30
                ).to(device)
                out = self.model(**batch)
                chunks.append(out.last_hidden_state[:, 0, :])  # [CLS] embedding
        return torch.cat(chunks, dim=0)


class AuthorEmbedding(nn.Module):
    """Learned author preferences: list of author lists -> (N, dim).

    Each author name is hashed into one of `num_buckets` learned vectors, and a paper's
    vector is the mean over its authors. nn.EmbeddingBag handles the variable number of
    authors per paper: all ids go in one flat tensor, and `offsets` marks where each paper starts.

    Uses crc32 rather than Python's hash(), which changes between processes and would
    scramble saved weights.
    """

    def __init__(self, dim: int = 32, num_buckets: int = 2 ** 16, max_authors: int = 10):
        super().__init__()
        self.num_buckets = num_buckets
        self.max_authors = max_authors
        self.bag = nn.EmbeddingBag(num_buckets, dim, mode="mean")
        nn.init.normal_(self.bag.weight, std=0.02)
        self.dim = dim

    def bucket(self, name: str) -> int:
        return zlib.crc32(" ".join(name.lower().split()).encode()) % self.num_buckets

    def forward(self, author_lists: list[list[str]]) -> torch.Tensor:
        device = self.bag.weight.device
        ids, offsets = [], []
        for authors in author_lists:
            offsets.append(len(ids))
            ids.extend(self.bucket(a) for a in authors[:self.max_authors])
        ids = torch.tensor(ids, dtype=torch.long, device=device)
        offsets = torch.tensor(offsets, dtype=torch.long, device=device)
        return self.bag(ids, offsets)  # papers with no authors get a zero vector


class arxiv_net(nn.Module):
    """Class for the neural network used to learn user's arxiv preferences

    Input = list of paper dicts ({"title": str, "abstract": str, "authors": list[str], ...})
    Output = one score per paper; sort descending (see `rank`) for the display order

    Architecture: [SPECTER2 text embedding (768) ; author embedding (author_dim)] -> MLP -> score

    Args:
        trainable:   which encoder weights to train, see PaperEncoder
        use_authors: include the learned author embedding
        author_dim:  size of the author embedding
        mlp_hidden:  hidden width of the MLP scoring head
        dropout:     dropout in the MLP head
    """

    def __init__(self, trainable: str = "none", use_authors: bool = True, author_dim: int = 32,
                 mlp_hidden: int = 256, dropout: float = 0.1, max_authors: int = 10):
        super(arxiv_net, self).__init__()

        self.encoder = PaperEncoder(trainable=trainable)
        self.authors = AuthorEmbedding(dim=author_dim, max_authors=max_authors) if use_authors else None

        in_dim = self.encoder.dim + (author_dim if use_authors else 0)
        self.head = nn.Sequential(
            nn.LayerNorm(in_dim),  # puts SPECTER2 and author features on a similar scale
            nn.Linear(in_dim, mlp_hidden),
            nn.GELU(),
            nn.Dropout(dropout),
            nn.Linear(mlp_hidden, mlp_hidden),
            nn.GELU(),
            nn.Dropout(dropout),
            nn.Linear(mlp_hidden, 1),
        )

    def forward(self, papers: list[dict], text_emb: torch.Tensor | None = None) -> torch.Tensor:
        """Returns a (num_papers,) tensor of scores; higher = show earlier.

        text_emb: optional precomputed `self.encoder(papers)`. With a frozen encoder these never
                  change, so each day's papers can be embedded once and reused across training steps.
        """
        if text_emb is None:
            text_emb = self.encoder(papers)
        features = [text_emb]
        if self.authors is not None:
            features.append(self.authors([p["authors"] for p in papers]))
        return self.head(torch.cat(features, dim=-1)).squeeze(-1)

    @torch.no_grad()
    def rank(self, papers: list[dict], text_emb: torch.Tensor | None = None) -> list[int]:
        """Indices into `papers` in display order (best first)."""
        was_training = self.training
        self.eval()
        scores = self(papers, text_emb)
        self.train(was_training)
        return torch.argsort(scores, descending=True).tolist()
