"""
SQLite database layer — schema management and connection handling.

Uses WAL mode for concurrent read/write access so that search can
operate while the crawler is still indexing.
"""

import logging
import sqlite3
import threading
from typing import Optional

from src.config import DATABASE_PATH

logger = logging.getLogger(__name__)

# ── Module-level connection pool (one connection per thread) ──────────────
_local = threading.local()
_db_path: str = DATABASE_PATH
_init_lock = threading.Lock()
_initialised = False


def set_db_path(path: str) -> None:
    """Override the default database path (call before any DB access)."""
    global _db_path, _initialised
    _db_path = path
    _initialised = False


def get_connection() -> sqlite3.Connection:
    """Return a thread-local SQLite connection with WAL mode enabled."""
    conn: Optional[sqlite3.Connection] = getattr(_local, "conn", None)
    if conn is None:
        conn = sqlite3.connect(_db_path, timeout=30)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.row_factory = sqlite3.Row
        _local.conn = conn
    return conn


def close_connection() -> None:
    """Close the thread-local connection if it exists."""
    conn: Optional[sqlite3.Connection] = getattr(_local, "conn", None)
    if conn is not None:
        conn.close()
        _local.conn = None


def init_db() -> None:
    """Create tables if they do not already exist (idempotent)."""
    global _initialised
    with _init_lock:
        if _initialised:
            return
        conn = get_connection()
        conn.executescript(_SCHEMA)
        conn.commit()
        _initialised = True
        logger.info("Database initialised at %s", _db_path)


# ── Schema ────────────────────────────────────────────────────────────────
_SCHEMA = """
CREATE TABLE IF NOT EXISTS crawl_jobs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    origin_url  TEXT    NOT NULL,
    max_depth   INTEGER NOT NULL,
    status      TEXT    NOT NULL DEFAULT 'pending',
    pages_crawled    INTEGER NOT NULL DEFAULT 0,
    pages_discovered INTEGER NOT NULL DEFAULT 0,
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS pages (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    url         TEXT    NOT NULL,
    job_id      INTEGER NOT NULL REFERENCES crawl_jobs(id),
    origin_url  TEXT    NOT NULL,
    depth       INTEGER NOT NULL,
    title       TEXT,
    body_text   TEXT,
    crawled_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(url, job_id)
);

CREATE TABLE IF NOT EXISTS crawl_queue (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id      INTEGER NOT NULL REFERENCES crawl_jobs(id),
    url         TEXT    NOT NULL,
    depth       INTEGER NOT NULL,
    status      TEXT    NOT NULL DEFAULT 'pending'
);

CREATE TABLE IF NOT EXISTS visited_urls (
    job_id      INTEGER NOT NULL REFERENCES crawl_jobs(id),
    url         TEXT    NOT NULL,
    PRIMARY KEY (job_id, url)
);

CREATE TABLE IF NOT EXISTS word_index (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    word        TEXT    NOT NULL,
    page_id     INTEGER NOT NULL REFERENCES pages(id),
    frequency   INTEGER NOT NULL DEFAULT 1
);

CREATE INDEX IF NOT EXISTS idx_word       ON word_index(word);
CREATE INDEX IF NOT EXISTS idx_pages_url  ON pages(url);
CREATE INDEX IF NOT EXISTS idx_pages_job  ON pages(job_id);
CREATE INDEX IF NOT EXISTS idx_queue_job  ON crawl_queue(job_id, status);
"""


# ── Helper functions ──────────────────────────────────────────────────────

def create_job(origin_url: str, max_depth: int) -> int:
    """Insert a new crawl job and return its id."""
    conn = get_connection()
    cur = conn.execute(
        "INSERT INTO crawl_jobs (origin_url, max_depth, status) VALUES (?, ?, 'running')",
        (origin_url, max_depth),
    )
    conn.commit()
    job_id: int = cur.lastrowid  # type: ignore[assignment]
    logger.info("Created crawl job %d for %s (depth=%d)", job_id, origin_url, max_depth)
    return job_id


def update_job_status(job_id: int, status: str,
                      pages_crawled: Optional[int] = None,
                      pages_discovered: Optional[int] = None) -> None:
    """Update a crawl job's status and optional counters."""
    conn = get_connection()
    parts = ["status = ?", "updated_at = CURRENT_TIMESTAMP"]
    params: list = [status]
    if pages_crawled is not None:
        parts.append("pages_crawled = ?")
        params.append(pages_crawled)
    if pages_discovered is not None:
        parts.append("pages_discovered = ?")
        params.append(pages_discovered)
    params.append(job_id)
    conn.execute(f"UPDATE crawl_jobs SET {', '.join(parts)} WHERE id = ?", params)
    conn.commit()


def get_all_jobs() -> list[dict]:
    """Return all crawl jobs as a list of dicts."""
    conn = get_connection()
    rows = conn.execute(
        "SELECT id, origin_url, max_depth, status, pages_crawled, "
        "pages_discovered, created_at, updated_at FROM crawl_jobs ORDER BY id DESC"
    ).fetchall()
    return [dict(r) for r in rows]


def get_job(job_id: int) -> Optional[dict]:
    """Return a single crawl job or None."""
    conn = get_connection()
    row = conn.execute(
        "SELECT id, origin_url, max_depth, status, pages_crawled, "
        "pages_discovered, created_at, updated_at FROM crawl_jobs WHERE id = ?",
        (job_id,),
    ).fetchone()
    return dict(row) if row else None


def insert_page(url: str, job_id: int, origin_url: str,
                depth: int, title: str, body_text: str) -> Optional[int]:
    """Insert a crawled page; return page id or None on duplicate."""
    conn = get_connection()
    try:
        cur = conn.execute(
            "INSERT INTO pages (url, job_id, origin_url, depth, title, body_text) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (url, job_id, origin_url, depth, title, body_text),
        )
        conn.commit()
        return cur.lastrowid  # type: ignore[return-value]
    except sqlite3.IntegrityError:
        return None


def insert_words(page_id: int, words: dict[str, int]) -> None:
    """Bulk-insert word frequencies for a given page."""
    conn = get_connection()
    conn.executemany(
        "INSERT INTO word_index (word, page_id, frequency) VALUES (?, ?, ?)",
        [(w, page_id, f) for w, f in words.items()],
    )
    conn.commit()


def mark_visited(job_id: int, url: str) -> None:
    """Record a URL as visited for a given job (ignore duplicates)."""
    conn = get_connection()
    conn.execute(
        "INSERT OR IGNORE INTO visited_urls (job_id, url) VALUES (?, ?)",
        (job_id, url),
    )
    conn.commit()


def is_visited(job_id: int, url: str) -> bool:
    """Check whether a URL has already been visited in this job."""
    conn = get_connection()
    row = conn.execute(
        "SELECT 1 FROM visited_urls WHERE job_id = ? AND url = ?",
        (job_id, url),
    ).fetchone()
    return row is not None


# ── Queue persistence (for resume) ───────────────────────────────────────

def save_queue_items(job_id: int, items: list[tuple[str, int]]) -> None:
    """Persist pending queue items for a job (url, depth)."""
    conn = get_connection()
    conn.execute("DELETE FROM crawl_queue WHERE job_id = ? AND status = 'pending'", (job_id,))
    conn.executemany(
        "INSERT INTO crawl_queue (job_id, url, depth, status) VALUES (?, ?, ?, 'pending')",
        [(job_id, url, depth) for url, depth in items],
    )
    conn.commit()


def load_queue_items(job_id: int) -> list[tuple[str, int]]:
    """Load pending queue items for a job (for resume)."""
    conn = get_connection()
    rows = conn.execute(
        "SELECT url, depth FROM crawl_queue WHERE job_id = ? AND status = 'pending'",
        (job_id,),
    ).fetchall()
    return [(r["url"], r["depth"]) for r in rows]


def load_visited_urls(job_id: int) -> set[str]:
    """Load all visited URLs for a job (for resume)."""
    conn = get_connection()
    rows = conn.execute(
        "SELECT url FROM visited_urls WHERE job_id = ?", (job_id,)
    ).fetchall()
    return {r["url"] for r in rows}


def search_pages(terms: list[str], max_results: int = 100) -> list[dict]:
    """
    Search indexed pages by terms.

    Returns dicts with keys: url, origin_url, depth, title, score.
    Score = sum of word frequencies across all matching terms,
    with a bonus for title matches.
    """
    if not terms:
        return []

    conn = get_connection()
    placeholders = ",".join("?" for _ in terms)
    query = f"""
        SELECT p.url, p.origin_url, p.depth, p.title,
               SUM(w.frequency) as score
        FROM word_index w
        JOIN pages p ON w.page_id = p.id
        WHERE w.word IN ({placeholders})
        GROUP BY p.url, p.origin_url, p.depth, p.title
        ORDER BY score DESC
        LIMIT ?
    """
    rows = conn.execute(query, [*terms, max_results]).fetchall()
    return [dict(r) for r in rows]
