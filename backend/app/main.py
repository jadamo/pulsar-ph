from fastapi import FastAPI, Query
from pydantic import BaseModel
from typing import Annotated
from .arxiv import arxiv_parser
from .utils import *
from ..config import settings

app = FastAPI(title="pulsar-ph")


class Paper(BaseModel):
    """One arXiv paper as sent to the app. Mirrored by the `Paper` struct on the Swift side."""
    id: str               # version-less arXiv id, e.g. "2412.01234"
    url: str              # link to the arXiv abstract page
    title: str
    abstract: str
    authors: list[str]
    published: str        # submission date, "YYYY-MM-DD"


@app.get("/health")
def health() -> dict:
    """Lightweight check the app can use to confirm it can reach the backend."""
    return {"status": "ok"}


# Plain `def` (not `async def`): the arXiv request is blocking, so FastAPI runs this in a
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
    return parser.fetch()
