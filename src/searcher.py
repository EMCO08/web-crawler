"""
Searcher — query parsing and relevance ranking.

Delegates to the ThreadSafeIndex for the actual index look-up so that
search can run concurrently while the crawler is writing.
"""

import logging
from typing import Optional

from src.indexer import ThreadSafeIndex
from src.config import MAX_SEARCH_RESULTS

logger = logging.getLogger(__name__)


class Searcher:
    """
    Stateless search facade over a ThreadSafeIndex.

    Relevancy heuristic:
    - Term-frequency score: sum of word frequencies across matching terms.
    - Title-match bonus: extra weight when query terms appear in the page title.
    """

    def __init__(self, index: ThreadSafeIndex) -> None:
        self._index = index

    def search(self, query: str) -> list[tuple[str, str, int]]:
        """
        Search for pages matching *query*.

        Args:
            query: Free-text search string.

        Returns:
            Sorted list of (relevant_url, origin_url, depth) triples.
        """
        if not query or not query.strip():
            return []
        logger.info("Search query: %r", query)
        results = self._index.search(query)
        logger.info("Search returned %d results", len(results))
        return results

    def search_detailed(self, query: str) -> list[dict]:
        """
        Like search() but returns full dicts with score for the API layer.

        Returns:
            List of dicts with keys: relevant_url, origin_url, depth, title, score.
        """
        if not query or not query.strip():
            return []
        return self._index.search_detailed(query)
