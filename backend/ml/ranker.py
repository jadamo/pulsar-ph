"""Connects `arxiv_net` to the app: ranks papers for the feed and retrains from the database.

One `Ranker` is shared by all requests (FastAPI runs them in parallel threads), so access to
the model is guarded by locks:
  _lock      - held while the model is used (embedding, scoring, training)
  _training  - held for a whole training run, so two runs never overlap

Typical flow:
  GET /feed           -> ranker.rank(papers)       embeds new papers (cached), scores, sorts
  POST /interactions  -> ranker.maybe_retrain()    retrains once enough new feedback has arrived
  DELETE /data        -> ranker.reset()            forgets everything learned
"""
import json
import logging
import threading
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import torch

from .. import db
from ..config import settings
from .network import SPECTER2_ADAPTER, arxiv_net
from .training_loops import action_level, reset_trainable, train

log = logging.getLogger("pulsar.ranker")

# Stored next to each cached embedding; if the encoder ever changes, old vectors are ignored.
ENCODER_ID = SPECTER2_ADAPTER


class Ranker:
    def __init__(self, weights_path: Path, device: str | None = None):
        self.weights_path = Path(weights_path)
        self.meta_path = self.weights_path.with_suffix(".json")
        # The encoder is the slow part, so it runs on the Mac's GPU (MPS) when available.
        # The small head and author embeddings stay on the CPU.
        self.device = device or ("mps" if torch.backends.mps.is_available() else "cpu")
        self._model: arxiv_net | None = None
        self._lock = threading.RLock()
        self._training = threading.Lock()

    # ------------------------------------------------------------------
    # Model loading / saving
    # ------------------------------------------------------------------

    @property
    def model(self) -> arxiv_net:
        """The network, loaded on first use (loading SPECTER2 takes a few seconds)."""
        with self._lock:
            if self._model is None:
                torch.manual_seed(0)
                model = arxiv_net()
                model.encoder.to(self.device)
                if self.weights_path.exists():
                    model.load_state_dict(torch.load(self.weights_path, map_location="cpu"), strict=False)
                model.eval()
                self._model = model
            return self._model

    def warm_up(self) -> None:
        """Load the model ahead of time (called in a background thread at server start)."""
        try:
            self.model
            log.info("Ranking model loaded (encoder on %s)", self.device)
        except Exception:
            log.exception("Couldn't load the ranking model; the feed will stay newest-first")

    def _save(self, model: arxiv_net) -> None:
        # Only the trainable parts; the frozen encoder is re-downloaded/cached by Hugging Face.
        state = {k: v for k, v in model.state_dict().items() if not k.startswith("encoder.")}
        self.weights_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.weights_path.with_suffix(".tmp")
        torch.save(state, tmp)
        tmp.replace(self.weights_path)  # atomic: never leaves a half-written weights file

    def _reload_saved_weights(self) -> None:
        """Put the in-memory model back to the last saved state (or untrained if none)."""
        if self._model is None:
            return
        reset_trainable(self._model)
        if self.weights_path.exists():
            self._model.load_state_dict(torch.load(self.weights_path, map_location="cpu"), strict=False)
        self._model.eval()

    # ------------------------------------------------------------------
    # Status
    # ------------------------------------------------------------------

    @property
    def is_trained(self) -> bool:
        return self.weights_path.exists()

    @property
    def is_training(self) -> bool:
        return self._training.locked()

    def meta(self) -> dict:
        """Stats from the last training run ({} if never trained)."""
        if not self.meta_path.exists():
            return {}
        return json.loads(self.meta_path.read_text())

    def new_signal_count(self) -> int:
        """Interactions logged since the last training run."""
        with db.connect() as conn:
            total = db.interaction_count(conn)
        return total - self.meta().get("interactions_seen", 0)

    def status(self) -> dict:
        return {
            "trained": self.is_trained,
            "is_training": self.is_training,
            "new_signals": self.new_signal_count(),
            "retrain_threshold": settings.min_signals_before_retrain,
            "last_training": self.meta() or None,
        }

    # ------------------------------------------------------------------
    # Embeddings and ranking
    # ------------------------------------------------------------------

    def embed(self, papers: list[dict]) -> torch.Tensor:
        """(N, 768) SPECTER2 embeddings on CPU, in the same order as `papers`.

        Uses the database cache; only papers never seen before go through the encoder.
        Papers must already be stored in the `papers` table.
        """
        if not papers:
            return torch.empty(0, 768)
        ids = [p["id"] for p in papers]
        with db.connect() as conn:
            vectors = db.get_embeddings(conn, ids, ENCODER_ID)

        missing = [p for p in papers if p["id"] not in vectors]
        if missing:
            with self._lock, torch.no_grad():
                new = self.model.encoder(missing).float().cpu().numpy()
            new_vectors = {p["id"]: v for p, v in zip(missing, new)}
            # Written in a separate short transaction so slow encoding never holds a DB lock
            with db.connect() as conn:
                db.put_embeddings(conn, new_vectors, ENCODER_ID)
            vectors.update(new_vectors)

        return torch.from_numpy(np.stack([vectors[i] for i in ids]))

    def score(self, papers: list[dict]) -> list[float]:
        """Model score per paper (higher = more likely to interest you)."""
        if not papers:
            return []
        embeddings = self.embed(papers)
        with self._lock, torch.no_grad():
            self.model.eval()
            return self.model(papers, embeddings).tolist()

    # ------------------------------------------------------------------
    # Training
    # ------------------------------------------------------------------

    def train_from_db(self) -> dict:
        """Retrain from scratch on all feedback in the database, then save.

        Returns {"trained": True, ...stats} or {"trained": False, "reason": ...}.
        """
        if not self._training.acquire(blocking=False):
            return {"trained": False, "reason": "A training run is already in progress."}
        try:
            with db.connect() as conn:
                examples = db.training_examples(conn, settings.max_unlabeled_for_training)
                interactions_seen = db.interaction_count(conn)
            levels = [action_level(p) for p in examples]
            if len(set(levels)) < 2:
                return {"trained": False,
                        "reason": "Need at least two kinds of feedback (e.g. some liked and some "
                                  "untouched papers) before there's anything to learn."}

            embeddings = self.embed(examples)
            with self._lock:
                model = self.model
                try:
                    reset_trainable(model)
                    stats = train(model, examples, embeddings, levels)
                    self._save(model)
                except Exception:
                    self._reload_saved_weights()
                    raise

            meta = {
                "trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "interactions_seen": interactions_seen,
                "num_papers": len(examples),
                "level_counts": dict(Counter(levels)),
                **stats,
            }
            self.meta_path.write_text(json.dumps(meta, indent=2))
            log.info("Retrained ranking model: %s", meta)
            return {"trained": True, **meta}
        finally:
            self._training.release()

    def maybe_retrain(self) -> None:
        """Retrain if enough new feedback has arrived. Safe to call after every interaction."""
        try:
            if not self.is_training and self.new_signal_count() >= settings.min_signals_before_retrain:
                result = self.train_from_db()
                if not result["trained"]:
                    log.info("Skipped retraining: %s", result["reason"])
        except Exception:
            log.exception("Retraining failed; keeping the previous model")

    def reset(self) -> None:
        """Forget everything learned (used when all data is purged)."""
        with self._training, self._lock:  # waits for any training run to finish first
            self.weights_path.unlink(missing_ok=True)
            self.meta_path.unlink(missing_ok=True)
            if self._model is not None:
                reset_trainable(self._model)
                self._model.eval()
