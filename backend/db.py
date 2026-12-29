"""SQLite storage for pulsar-ph.

Tables
------
papers        Every paper the feed has shown. Kept so saved papers survive after they
              drop out of arXiv's recent listings, and as the corpus for training.
interactions  Append-only log of user actions (click / like / unlike / save / unsave /
              hide / unhide). This is the reinforcement signal for `arxiv_net`: likes, saves,
              and clicks are positive; hides are negative. Rows are never edited.
paper_state   Current per-paper status (liked? saved? hidden? how many clicks?), updated
              together with `interactions` so the app can show the right state cheaply.
paper_embeddings  Cached SPECTER2 vectors, so each paper is run through the encoder once.

Usage
-----
    with connect() as conn:
        record_interaction(conn, "2412.01234", "save")

`connect()` commits on success and rolls back if anything inside the block raises.
"""
import json
import sqlite3

import numpy as np
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Literal, get_args

from .config import settings

InteractionType = Literal["click", "like", "unlike", "save", "unsave", "hide", "unhide"]
INTERACTION_TYPES: tuple[str, ...] = get_args(InteractionType)

# Kept separate from SCHEMA because `_migrate` reuses them to rebuild the table.
INTERACTIONS_TABLE = f"""
CREATE TABLE IF NOT EXISTS interactions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    paper_id    TEXT NOT NULL REFERENCES papers(id),
    type        TEXT NOT NULL CHECK (type IN ({", ".join(f"'{t}'" for t in INTERACTION_TYPES)})),
    created_at  TEXT NOT NULL              -- UTC timestamp
);
"""
INTERACTIONS_INDEXES = """
CREATE INDEX IF NOT EXISTS idx_interactions_paper ON interactions(paper_id);
CREATE INDEX IF NOT EXISTS idx_interactions_time  ON interactions(created_at);
"""

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS papers (
    id          TEXT PRIMARY KEY,          -- version-less arXiv id, e.g. "2412.01234"
    url         TEXT NOT NULL,
    title       TEXT NOT NULL,
    abstract    TEXT NOT NULL,
    authors     TEXT NOT NULL,             -- JSON list of names
    published   TEXT NOT NULL,             -- "YYYY-MM-DD"
    first_seen  TEXT NOT NULL              -- UTC timestamp the feed first showed it
);

{INTERACTIONS_TABLE}
{INTERACTIONS_INDEXES}

CREATE TABLE IF NOT EXISTS paper_state (
    paper_id     TEXT PRIMARY KEY REFERENCES papers(id),
    liked        INTEGER NOT NULL DEFAULT 0,
    saved        INTEGER NOT NULL DEFAULT 0,
    saved_at     TEXT,                     -- when it was (most recently) saved; NULL if not saved
    click_count  INTEGER NOT NULL DEFAULT 0,
    hidden       INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS paper_embeddings (
    paper_id  TEXT PRIMARY KEY REFERENCES papers(id),
    encoder   TEXT NOT NULL,               -- which model produced it; recomputed if this changes
    vector    BLOB NOT NULL                -- float32 array stored as raw bytes
);
"""


class UnknownPaperError(KeyError):
    """Raised when an interaction refers to a paper the database has never seen."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ----------------------------------------------------------------------
# Connection / setup
# ----------------------------------------------------------------------

@contextmanager
def connect(path: Path | None = None) -> Iterator[sqlite3.Connection]:
    """Open a connection, commit if the block succeeds, roll back if it raises, always close.

    One short-lived connection per request keeps things simple and thread-safe
    (FastAPI runs plain `def` endpoints in worker threads).
    """
    conn = sqlite3.connect(path or settings.database_path)
    conn.row_factory = sqlite3.Row          # rows behave like dicts: row["title"]
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(path: Path | None = None) -> None:
    """Create the database file and tables if they don't exist yet. Safe to call repeatedly."""
    path = Path(path or settings.database_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with connect(path) as conn:
        conn.execute("PRAGMA journal_mode = WAL")  # lets reads happen while a write is in progress
        conn.executescript(SCHEMA)
        _migrate(conn)


def _migrate(conn: sqlite3.Connection) -> None:
    """Upgrade a database created by an older version of this file. Does nothing if up to date.

    SQLite can add columns in place, but can't change a CHECK constraint, so when a new
    interaction type is added the `interactions` table is rebuilt with all rows copied over.
    A backup is written before rebuilding.
    """
    # paper_state.hidden (added with the hide feature)
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(paper_state)")}
    if "hidden" not in columns:
        conn.execute("ALTER TABLE paper_state ADD COLUMN hidden INTEGER NOT NULL DEFAULT 0")
        conn.commit()

    # interactions.type CHECK must allow every type in INTERACTION_TYPES
    table_sql = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'interactions'"
    ).fetchone()["sql"]
    if any(f"'{t}'" not in table_sql for t in INTERACTION_TYPES):
        backup(conn)
        conn.executescript(f"""
            BEGIN;
            ALTER TABLE interactions RENAME TO interactions_old;
            {INTERACTIONS_TABLE}
            INSERT INTO interactions (id, paper_id, type, created_at)
                SELECT id, paper_id, type, created_at FROM interactions_old;
            DROP TABLE interactions_old;
            {INTERACTIONS_INDEXES}
            COMMIT;
        """)


# ----------------------------------------------------------------------
# Papers
# ----------------------------------------------------------------------

def upsert_papers(conn: sqlite3.Connection, papers: list[dict]) -> None:
    """Insert new papers; refresh metadata (e.g. a revised abstract) for ones already stored."""
    now = _now()
    conn.executemany(
        """
        INSERT INTO papers (id, url, title, abstract, authors, published, first_seen)
        VALUES (:id, :url, :title, :abstract, :authors, :published, :first_seen)
        ON CONFLICT(id) DO UPDATE SET
            url = excluded.url,
            title = excluded.title,
            abstract = excluded.abstract,
            authors = excluded.authors,
            published = excluded.published
        """,
        [{**p, "authors": json.dumps(p["authors"]), "first_seen": now} for p in papers],
    )


def attach_state(conn: sqlite3.Connection, papers: list[dict]) -> list[dict]:
    """Return copies of `papers` with `liked`, `saved`, and `hidden` booleans added."""
    if not papers:
        return []
    ids = [p["id"] for p in papers]
    placeholders = ",".join("?" * len(ids))
    rows = conn.execute(
        f"SELECT paper_id, {', '.join(STATE_FLAGS)} FROM paper_state WHERE paper_id IN ({placeholders})",
        ids,
    ).fetchall()
    state = {r["paper_id"]: r for r in rows}
    return [{**p, **_flags(state.get(p["id"]))} for p in papers]


# The per-paper yes/no flags sent to the app alongside each paper.
STATE_FLAGS = ("liked", "saved", "hidden")


def _flags(row: sqlite3.Row | None) -> dict:
    """{"liked": bool, "saved": bool, "hidden": bool}; all False for papers with no state yet."""
    return {f: bool(row[f]) if row is not None else False for f in STATE_FLAGS}


def saved_papers(conn: sqlite3.Connection) -> list[dict]:
    """All currently saved papers, most recently saved first."""
    rows = conn.execute(
        """
        SELECT p.*, s.liked, s.saved, s.hidden
        FROM papers p JOIN paper_state s ON s.paper_id = p.id
        WHERE s.saved = 1
        ORDER BY s.saved_at DESC
        """
    ).fetchall()
    return [_paper_from_row(r) for r in rows]


def _paper_from_row(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "url": row["url"],
        "title": row["title"],
        "abstract": row["abstract"],
        "authors": json.loads(row["authors"]),
        "published": row["published"],
        **_flags(row),
    }


# ----------------------------------------------------------------------
# Interactions
# ----------------------------------------------------------------------

# How each interaction type changes `paper_state`. In SQLite UPDATEs, expressions on the
# right-hand side see the row's *old* values, so `saved_at` below checks the pre-update `saved`.
_STATE_UPDATES: dict[str, str] = {
    "click":  "click_count = click_count + 1",
    "like":   "liked = 1",
    "unlike": "liked = 0",
    # Re-saving an already-saved paper keeps its original saved_at
    "save":   "saved_at = CASE WHEN saved = 1 THEN saved_at ELSE :now END, saved = 1",
    "unsave": "saved = 0, saved_at = NULL",
    "hide":   "hidden = 1",
    "unhide": "hidden = 0",
}


def record_interaction(conn: sqlite3.Connection, paper_id: str, type: InteractionType) -> dict:
    """Log an interaction and update the paper's current state.

    Returns {"paper_id", "liked", "saved", "hidden"} after the update.
    Raises UnknownPaperError if the paper isn't in the database.
    """
    if type not in INTERACTION_TYPES:
        raise ValueError(f"unknown interaction type {type!r}")
    if conn.execute("SELECT 1 FROM papers WHERE id = ?", (paper_id,)).fetchone() is None:
        raise UnknownPaperError(paper_id)

    now = _now()
    conn.execute(
        "INSERT INTO interactions (paper_id, type, created_at) VALUES (?, ?, ?)",
        (paper_id, type, now),
    )
    conn.execute("INSERT INTO paper_state (paper_id) VALUES (?) ON CONFLICT DO NOTHING", (paper_id,))
    conn.execute(
        f"UPDATE paper_state SET {_STATE_UPDATES[type]} WHERE paper_id = :paper_id",
        {"paper_id": paper_id, "now": now},
    )

    row = conn.execute(
        f"SELECT {', '.join(STATE_FLAGS)} FROM paper_state WHERE paper_id = ?", (paper_id,)
    ).fetchone()
    return {"paper_id": paper_id, **_flags(row)}


def interaction_count(conn: sqlite3.Connection) -> int:
    """Total number of logged interactions (used to decide when to retrain)."""
    return conn.execute("SELECT COUNT(*) FROM interactions").fetchone()[0]


# ----------------------------------------------------------------------
# Machine learning: training data and embedding cache
# ----------------------------------------------------------------------

def training_examples(conn: sqlite3.Connection, max_unlabeled: int = 2000) -> list[dict]:
    """Papers for training, each with liked/saved/hidden flags and click_count.

    Returns every paper with any feedback, plus up to `max_unlabeled` of the most recently
    shown papers with no feedback (the "Ignore" examples).
    """
    columns = """p.*, COALESCE(s.liked, 0) AS liked, COALESCE(s.saved, 0) AS saved,
                 COALESCE(s.hidden, 0) AS hidden, COALESCE(s.click_count, 0) AS click_count"""
    has_feedback = "(s.liked = 1 OR s.saved = 1 OR s.hidden = 1 OR s.click_count > 0)"
    labeled = conn.execute(
        f"SELECT {columns} FROM papers p JOIN paper_state s ON s.paper_id = p.id WHERE {has_feedback}"
    ).fetchall()
    unlabeled = conn.execute(
        f"""SELECT {columns} FROM papers p LEFT JOIN paper_state s ON s.paper_id = p.id
            WHERE s.paper_id IS NULL OR NOT {has_feedback}
            ORDER BY p.first_seen DESC, p.published DESC
            LIMIT ?""",
        (max_unlabeled,),
    ).fetchall()
    return [{**_paper_from_row(r), "click_count": r["click_count"]} for r in labeled + unlabeled]


def get_embeddings(conn: sqlite3.Connection, paper_ids: list[str], encoder: str) -> dict[str, np.ndarray]:
    """Cached embeddings for whichever of `paper_ids` have one from `encoder`."""
    if not paper_ids:
        return {}
    placeholders = ",".join("?" * len(paper_ids))
    rows = conn.execute(
        f"SELECT paper_id, vector FROM paper_embeddings WHERE encoder = ? AND paper_id IN ({placeholders})",
        [encoder, *paper_ids],
    ).fetchall()
    return {r["paper_id"]: np.frombuffer(r["vector"], dtype=np.float32) for r in rows}


def put_embeddings(conn: sqlite3.Connection, vectors: dict[str, np.ndarray], encoder: str) -> None:
    """Store (or replace) embeddings. Papers must already be in the `papers` table."""
    conn.executemany(
        """INSERT INTO paper_embeddings (paper_id, encoder, vector) VALUES (?, ?, ?)
           ON CONFLICT(paper_id) DO UPDATE SET encoder = excluded.encoder, vector = excluded.vector""",
        [(pid, encoder, np.asarray(v, dtype=np.float32).tobytes()) for pid, v in vectors.items()],
    )


# ----------------------------------------------------------------------
# Reset
# ----------------------------------------------------------------------

def backup(conn: sqlite3.Connection, backup_dir: Path | None = None) -> Path:
    """Copy the whole database to `<data dir>/backups/pulsar-<UTC timestamp>.db` and return the path.

    Uses SQLite's online backup API, which is safe to run while the database is open.
    """
    backup_dir = Path(backup_dir or Path(settings.database_path).parent / "backups")
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = backup_dir / f"pulsar-{stamp}.db"
    dest = sqlite3.connect(path)
    try:
        conn.backup(dest)
    finally:
        dest.close()
    return path


def purge_all(conn: sqlite3.Connection) -> dict:
    """Delete every paper, interaction, and liked/saved state. Tables are kept, just emptied.

    Returns how many papers and interactions were deleted.
    """
    counts = {
        "papers_deleted": conn.execute("SELECT COUNT(*) FROM papers").fetchone()[0],
        "interactions_deleted": conn.execute("SELECT COUNT(*) FROM interactions").fetchone()[0],
    }
    # Children before parents, so foreign keys are never violated mid-way
    conn.execute("DELETE FROM paper_embeddings")
    conn.execute("DELETE FROM interactions")
    conn.execute("DELETE FROM paper_state")
    conn.execute("DELETE FROM papers")
    return counts
