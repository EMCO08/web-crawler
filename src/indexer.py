"""
Indexer — thread-safe inverted index backed by SQLite.

The ThreadSafeIndex provides an in-memory cache for fast search while
persisting every page and its word frequencies to the database.
"""

import logging
import threading
from typing import Optional

from src import database as db
from src.config import TITLE_MATCH_BONUS, MAX_SEARCH_RESULTS

logger = logging.getLogger(__name__)


class ThreadSafeIndex:
    """
    Inverted index: word → list of {url, origin_url, depth, frequency}.

    All mutations are guarded by a threading.Lock so the crawler threads
    can write while the search handler reads safely.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        # word -> list of dicts
        self._index: dict[str, list[dict]] = {}

    def add_page(self, url: str, origin_url: str, depth: int,
                 title: str, body_text: str,
                 words: dict[str, int], job_id: int) -> None:
        """
        Index a page: persist to SQLite and update the in-memory structure.

        Args:
            url: The crawled page URL.
            origin_url: The origin URL of the crawl job.
            depth: Hop distance from origin.
            title: Page title extracted from HTML.
            body_text: Visible body text.
            words: Mapping of word -> frequency count.
            job_id: The crawl job ID.
        """
        # Persist to database
        page_id = db.insert_page(url, job_id, origin_url, depth, title, body_text)
        if page_id is None:
            logger.debug("Page already indexed: %s", url)
            return

        if words:
            db.insert_words(page_id, words)

        # Update in-memory index
        entry = {
            "url": url,
            "origin_url": origin_url,
            "depth": depth,
            "title": title,
        }

        with self._lock:
            for word, freq in words.items():
                record = {**entry, "frequency": freq}
                if word not in self._index:
                    self._index[word] = []
                self._index[word].append(record)

        logger.debug("Indexed page %s (%d words)", url, len(words))

    def search(self, query: str) -> list[tuple[str, str, int]]:
        """
        Search the index for pages matching *query*.

        Returns a sorted list of (relevant_url, origin_url, depth) triples
        ranked by relevance score (term frequency + title bonus).
        """
        terms = [t.lower() for t in query.split() if len(t) >= 2]
        if not terms:
            return []

        # Aggregate scores per URL
        scores: dict[str, dict] = {}  # url -> {origin_url, depth, score}

        with self._lock:
            for term in terms:
                entries = self._index.get(term, [])
                for e in entries:
                    key = e["url"]
                    if key not in scores:
                        scores[key] = {
                            "origin_url": e["origin_url"],
                            "depth": e["depth"],
                            "score": 0.0,
                        }
                    scores[key]["score"] += e["frequency"]
                    # Title match bonus
                    if e.get("title") and term in e["title"].lower():
                        scores[key]["score"] += TITLE_MATCH_BONUS

        # Sort by score descending
        ranked = sorted(scores.items(), key=lambda x: x[1]["score"], reverse=True)
        return [
            (url, info["origin_url"], info["depth"])
            for url, info in ranked[:MAX_SEARCH_RESULTS]
        ]

    def search_detailed(self, query: str) -> list[dict]:
        """
        Like search() but returns dicts with score for the API layer.
        """
        terms = [t.lower() for t in query.split() if len(t) >= 2]
        if not terms:
            return []

        scores: dict[str, dict] = {}

        with self._lock:
            for term in terms:
                entries = self._index.get(term, [])
                for e in entries:
                    key = e["url"]
                    if key not in scores:
                        scores[key] = {
                            "relevant_url": e["url"],
                            "origin_url": e["origin_url"],
                            "depth": e["depth"],
                            "title": e.get("title", ""),
                            "score": 0.0,
                        }
                    scores[key]["score"] += e["frequency"]
                    if e.get("title") and term in e["title"].lower():
                        scores[key]["score"] += TITLE_MATCH_BONUS

        ranked = sorted(scores.values(), key=lambda x: x["score"], reverse=True)
        return ranked[:MAX_SEARCH_RESULTS]

    def rebuild_from_db(self) -> None:
        """
        Populate the in-memory index from the database (used on restart).
        """
        logger.info("Rebuilding in-memory index from database...")
        conn = db.get_connection()
        rows = conn.execute(
            "SELECT w.word, w.frequency, p.url, p.origin_url, p.depth, p.title "
            "FROM word_index w JOIN pages p ON w.page_id = p.id"
        ).fetchall()

        with self._lock:
            self._index.clear()
            for r in rows:
                entry = {
                    "url": r["url"],
                    "origin_url": r["origin_url"],
                    "depth": r["depth"],
                    "title": r["title"] or "",
                    "frequency": r["frequency"],
                }
                word = r["word"]
                if word not in self._index:
                    self._index[word] = []
                self._index[word].append(entry)

        logger.info("Rebuilt index: %d terms loaded", len(self._index))
