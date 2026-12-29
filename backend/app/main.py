from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel
from typing import Annotated
from .arxiv import arxiv_parser
from .utils import *
from .. import db
from ..config import settings


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()  # create the SQLite file/tables on first run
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


# FastAPI runs this in a
# worker thread instead of stalling the server while waiting on arXiv.
@app.get("/arxiv/paper_list", response_model=list[Paper])
def create_full_paper_list(start_date: str | None = None,
                           end_date: str | None = None,
                           num_papers: Annotated[int, Query(title="Number of papers to fetch", lt=256)] = 100):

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


@app.post("/interactions", response_model=PaperState)
def create_interaction(interaction: InteractionIn):
    """Record a click / like / unlike / save / unsave and return the paper's new state."""
    with db.connect() as conn:
        try:
            return db.record_interaction(conn, interaction.paper_id, interaction.type)
        except db.UnknownPaperError:
            raise HTTPException(status_code=404, detail=f"Unknown paper {interaction.paper_id!r}")


@app.get("/saved", response_model=list[Paper])
def list_saved_papers():
    """All saved papers, most recently saved first."""
    with db.connect() as conn:
        return db.saved_papers(conn)


class PurgeResult(BaseModel):
    papers_deleted: int
    interactions_deleted: int
    backup_path: str      # where the pre-purge copy of the database was written


@app.delete("/data", response_model=PurgeResult)
def purge_data():
    """Erase all papers, likes, saves, and interaction history, to start from scratch.

    A backup of the database is written first (see `backup_path`), so a purge can be undone
    by stopping the server and copying the backup over backend/data/pulsar.db.
    """
    with db.connect() as conn:
        backup_path = db.backup(conn)
        counts = db.purge_all(conn)
    return {**counts, "backup_path": str(backup_path)}
