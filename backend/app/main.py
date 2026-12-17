from fastapi import FastAPI, Query
from pydantic import BaseModel
from typing import Annotated
from .arxiv import arxiv_parser
from .utils import *

app = FastAPI()

class papers_list(BaseModel):
    papers: list | None = None
    start_date: str | None = None
    end_date: str | None = None
    num_papers: int = 100


@app.get("/arxiv/paper_list")
async def create_full_paper_list(start_date:str = get_week_ago_date(), 
                                 end_date:str = get_current_date(), 
                                 num_papers: Annotated[int, Query(title="Number of papers to fetch", lt=256)] = 100):

    parser = arxiv_parser(
        category="cat:astro-ph.CO",
        start_date=start_date,
        end_date=end_date,
        max_results=num_papers,
    )
    papers = parser.fetch()

    return papers
