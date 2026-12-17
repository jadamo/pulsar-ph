# File that contains functions to interact with the arXiv API
import re
import urllib, urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime


ATOM_NS = "http://www.w3.org/2005/Atom"
ARXIV_NS = "http://arxiv.org/schemas/atom"
ARXIV_API_URL = "http://export.arxiv.org/api/query"

class  arxiv_parser:
    """
    Fetches arXiv submissions for a given category and date range,
    extracting titles, abstracts, authors, and URLs.

    Args:
        category:    arXiv category string, e.g. "cat:astro-ph.CO"
        start_date:  inclusive start date as a datetime or "YYYYMMDD" string
        end_date:    inclusive end date as a datetime or "YYYYMMDD" string
        max_results: maximum number of results to return (default 100)
    """

    def __init__(self, category: str, start_date: str | datetime, end_date: str | datetime, max_results: int = 100,
    ):
        self.category = category
        self.start_date = self._to_date_str(start_date)
        self.end_date = self._to_date_str(end_date)
        self.max_results = max_results

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    def fetch(self) -> list[dict]:
        """Query the arXiv API and return a list of papers (newest first). Each entry is a dict:

            {"id": str, "url": str, "title": str, "abstract": str,
             "authors": list[str], "published": str}

        `id` is the version-less arXiv identifier (e.g. "2412.01234"), stable across revisions.
        `published` is the original submission date as "YYYY-MM-DD".
        """
        url = self._build_url()
        raw = self._get(url)
        return self._parse(raw)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _to_date_str(self, date: str | datetime) -> str:
        if isinstance(date, datetime):
            return date.strftime("%Y%m%d")
        return str(date)

    def _build_url(self) -> str:
        date_filter = f"submittedDate:[{self.start_date}0000 TO {self.end_date}2359]"
        combined_query = f"({self.category}) AND {date_filter}"
        params = urllib.parse.urlencode({
            "search_query": combined_query,
            "start": 0,
            "max_results": self.max_results,
            "sortBy": "submittedDate",
            "sortOrder": "descending",
        })
        return f"{ARXIV_API_URL}?{params}"

    def _get(self, url: str) -> bytes:
        with urllib.request.urlopen(url) as response:
            return response.read()

    def _parse(self, raw: bytes) -> list[dict]:
        root = ET.fromstring(raw)
        papers = []
        for entry in root.findall(f"{{{ATOM_NS}}}entry"):
            authors = [
                self._text(author, f"{{{ATOM_NS}}}name")
                for author in entry.findall(f"{{{ATOM_NS}}}author")
            ]
            papers.append({
                "id": self._entry_id(entry),
                "url": self._entry_url(entry),
                "title": self._text(entry, f"{{{ATOM_NS}}}title"),
                "abstract": self._text(entry, f"{{{ATOM_NS}}}summary"),
                "authors": authors,
                # Atom timestamps look like "2024-12-16T18:59:59Z"; keep just the date
                "published": self._text(entry, f"{{{ATOM_NS}}}published")[:10],
            })
        return papers

    def _entry_id(self, entry: ET.Element) -> str:
        # <id> looks like "http://arxiv.org/abs/2412.01234v2" (or ".../abs/astro-ph/0601001v1"
        # for old-style ids). Strip the prefix and version so the id is stable across revisions.
        raw_id = self._text(entry, f"{{{ATOM_NS}}}id")
        raw_id = raw_id.split("/abs/", 1)[-1]
        return re.sub(r"v\d+$", "", raw_id)

    def _text(self, element: ET.Element, tag: str) -> str:
        node = element.find(tag)
        if node is None or node.text is None:
            return ""
        return " ".join(node.text.split())  # collapse whitespace

    def _entry_url(self, entry: ET.Element) -> str:
        # Prefer the abs link; fall back to the id element
        for link in entry.findall(f"{{{ATOM_NS}}}link"):
            if link.get("title") == "pdf":
                continue
            href = link.get("href", "")
            if href:
                return href
        return self._text(entry, f"{{{ATOM_NS}}}id")
