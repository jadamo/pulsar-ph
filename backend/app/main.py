import logging
import threading
from contextlib import asynccontextmanager
from fastapi import BackgroundTasks, FastAPI, HTTPException, Query
from pydantic import BaseModel
from typing import Annotated
from .arxiv import arxiv_parser
from .utils import *
from .. import db
from ..config import settings
from ..ml.ranker import Ranker

# Show this app's log messages (e.g. "Retrained ranking model") in the server terminal,
# formatted like uvicorn's own lines.
_handler = logging.StreamHandler()
_handler.setFormatter(logging.Formatter("%(levelname)s:     [%(name)s] %(message)s"))
logging.getLogger("pulsar").addHandler(_handler)
logging.getLogger("pulsar").setLevel(logging.INFO)

log = logging.getLogger("pulsar.api")

# One shared ranking model for all requests (see backend/ml/ranker.py)
ranker = Ranker(settings.model_weights_path)


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()  # create the SQLite file/tables on first run
    # Load SPECTER2 in the background so the server starts instantly and the
    # first /feed request doesn't have to wait for it.
    threading.Thread(target=ranker.warm_up, daemon=True).start()
    yield


app = FastAPI(title="pulsar-ph", lifespan=lifespan)


class Paper(BaseModel):
    """One arXiv paper as sent to the app. Mirrored by the `Paper` struct on the Swift side."""
    id: str               # version-less arXiv id, e.g. "2412.01234"
    url: str              # link to the arXiv abstract page
    title: str
    abstract: str
    authors: list[str]
    published: str        # submission date, "YYYY-MM-DD"
    liked: bool = False   # current user state, from the database
    saved: bool = False
    hidden: bool = False
    score: float | None = None   # ranking model's score (only from /feed, once a model is trained)


class InteractionIn(BaseModel):
    """Body of POST /interactions."""
    paper_id: str
    type: db.InteractionType   # "click" | "like" | "unlike" | "save" | "unsave" | "hide" | "unhide"


class PaperState(BaseModel):
    """A paper's state after an interaction, so the app can confirm what it shows."""
    paper_id: str
    liked: bool
    saved: bool
    hidden: bool


@app.get("/health")
def health() -> dict:
    """Lightweight check the app can use to confirm it can reach the backend."""
    return {"status": "ok"}


def fetch_recent_papers(start_date: str | None, end_date: str | None, num_papers: int) -> list[dict]:
    """Fetch papers from arXiv, store them, and add the user's liked/saved/hidden flags."""
    # Defaults are computed per request; as default arguments they'd be frozen at server start.
    start_date = start_date or get_week_ago_date()
    end_date = end_date or get_current_date()

    # e.g. ["astro-ph.CO", "astro-ph.GA"] -> "cat:astro-ph.CO OR cat:astro-ph.GA"
    category = " OR ".join(f"cat:{c}" for c in settings.arxiv_categories)

    parser = arxiv_parser(
        category=category,
        start_date=start_date,
        end_date=end_date,
        max_results=num_papers,
    )
    papers = parser.fetch()

    # Remember every paper shown (so it can be saved/liked later), and add liked/saved flags.
    with db.connect() as conn:
        db.upsert_papers(conn, papers)
        return db.attach_state(conn, papers)


# FastAPI runs this in a
# worker thread instead of stalling the server while waiting on arXiv.
@app.get("/arxiv/paper_list", response_model=list[Paper])
def create_full_paper_list(start_date: str | None = None,
                           end_date: str | None = None,
                           num_papers: Annotated[int, Query(title="Number of papers to fetch", lt=256)] = 100):
    """Recent papers, newest first (no personalization)."""
    return fetch_recent_papers(start_date, end_date, num_papers)


@app.get("/feed", response_model=list[Paper])
def personalized_feed(start_date: str | None = None,
                      end_date: str | None = None,
                      num_papers: Annotated[int, Query(title="Number of papers to fetch", lt=256)] = 100):
    """Recent papers ordered for you: best-scoring first, hidden papers last.

    Until a model has been trained (see /model/status), papers stay newest-first. If ranking
    fails for any reason, the feed falls back to newest-first rather than erroring.
    """
    papers = fetch_recent_papers(start_date, end_date, num_papers)
    try:
        if ranker.is_trained:
            for paper, score in zip(papers, ranker.score(papers)):
                paper["score"] = score
            papers.sort(key=lambda p: -p["score"])
        else:
            ranker.embed(papers)  # cache embeddings now so the first training run is quick
    except Exception:
        log.exception("Ranking failed; returning papers newest-first")

    # Hidden papers always go to the bottom (stable sort keeps the order otherwise)
    papers.sort(key=lambda p: p["hidden"])
    return papers


@app.post("/interactions", response_model=PaperState)
def create_interaction(interaction: InteractionIn, background_tasks: BackgroundTasks):
    """Record a click / like / unlike / save / unsave / hide / unhide and return the paper's new state.

    Once enough new feedback has accumulated, the ranking model retrains in the background
    (after this response has been sent, so the app never waits for it).
    """
    with db.connect() as conn:
        try:
            state = db.record_interaction(conn, interaction.paper_id, interaction.type)
        except db.UnknownPaperError:
            raise HTTPException(status_code=404, detail=f"Unknown paper {interaction.paper_id!r}")
    background_tasks.add_task(ranker.maybe_retrain)
    return state


@app.get("/saved", response_model=list[Paper])
def list_saved_papers():
    """All saved papers, most recently saved first."""
    with db.connect() as conn:
        return db.saved_papers(conn)


@app.get("/model/status")
def model_status() -> dict:
    """Whether a ranking model exists, how much new feedback it hasn't seen, and last training stats."""
    return ranker.status()


@app.post("/model/train")
def train_model() -> dict:
    """Retrain the ranking model now, regardless of how much new feedback there is."""
    return ranker.train_from_db()


class PurgeResult(BaseModel):
    papers_deleted: int
    interactions_deleted: int
    backup_path: str      # where the pre-purge copy of the database was written


@app.delete("/data", response_model=PurgeResult)
def purge_data():
    """Erase all papers, likes, saves, interaction history, and the trained ranking model.

    A backup of the database is written first (see `backup_path`), so a purge can be undone
    by stopping the server, copying the backup over backend/data/pulsar.db, and retraining.
    """
    with db.connect() as conn:
        backup_path = db.backup(conn)
        counts = db.purge_all(conn)
    ranker.reset()
    return {**counts, "backup_path": str(backup_path)}
