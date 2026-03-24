"""
HTML parser — link extraction and text extraction using *only* html.parser.

Provides two public helpers:
  - extract_links(html, base_url) -> list of absolute URLs
  - extract_text(html) -> (title, body_text, word_frequencies)
"""

import logging
import re
from collections import Counter
from html.parser import HTMLParser
from typing import Optional
from urllib.parse import urljoin, urlparse

logger = logging.getLogger(__name__)

# Tags whose content is invisible / non-textual
_SKIP_TAGS = frozenset({"script", "style", "noscript", "svg", "math", "head"})

# Minimum word length for indexing
_MIN_WORD_LEN = 2


# ── Link extractor ────────────────────────────────────────────────────────

class _LinkExtractor(HTMLParser):
    """HTMLParser subclass that collects href values from <a> tags."""

    def __init__(self, base_url: str) -> None:
        super().__init__()
        self.base_url = base_url
        self.links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        """Extract href from anchor tags and resolve to absolute URLs."""
        if tag != "a":
            return
        for name, value in attrs:
            if name == "href" and value:
                absolute = urljoin(self.base_url, value)
                parsed = urlparse(absolute)
                # Keep only http(s) links, strip fragments
                if parsed.scheme in ("http", "https"):
                    clean = parsed._replace(fragment="").geturl()
                    self.links.append(clean)

    def error(self, message: str) -> None:  # type: ignore[override]
        """Override required by HTMLParser."""
        logger.debug("LinkExtractor parse error: %s", message)


# ── Text extractor ────────────────────────────────────────────────────────

class _TextExtractor(HTMLParser):
    """HTMLParser subclass that extracts visible text and the <title>."""

    def __init__(self) -> None:
        super().__init__()
        self.title: str = ""
        self._in_title: bool = False
        self._skip_depth: int = 0
        self._chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        """Track when we enter skip-tags or the title tag."""
        if tag in _SKIP_TAGS:
            self._skip_depth += 1
        if tag == "title":
            self._in_title = True

    def handle_endtag(self, tag: str) -> None:
        """Track when we leave skip-tags or the title tag."""
        if tag in _SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
        if tag == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        """Collect visible text content."""
        if self._in_title:
            self.title += data
        if self._skip_depth == 0:
            self._chunks.append(data)

    def get_text(self) -> str:
        """Return concatenated visible text."""
        return " ".join(self._chunks)

    def error(self, message: str) -> None:  # type: ignore[override]
        """Override required by HTMLParser."""
        logger.debug("TextExtractor parse error: %s", message)


# ── Public API ────────────────────────────────────────────────────────────

_WORD_RE = re.compile(r"[a-zA-Z0-9]+")


def extract_links(html: str, base_url: str) -> list[str]:
    """Parse *html* and return a list of absolute HTTP(S) URLs found in <a> tags."""
    parser = _LinkExtractor(base_url)
    try:
        parser.feed(html)
    except Exception:
        logger.warning("Failed to parse links from %s", base_url, exc_info=True)
    return parser.links


def extract_text(html: str) -> tuple[str, str, dict[str, int]]:
    """
    Parse *html* and return ``(title, body_text, word_frequencies)``.

    ``word_frequencies`` maps each lower-cased word (≥ 2 chars) to its
    occurrence count in the body text.
    """
    parser = _TextExtractor()
    try:
        parser.feed(html)
    except Exception:
        logger.warning("Failed to extract text", exc_info=True)

    title = parser.title.strip()
    body = parser.get_text()

    words = _WORD_RE.findall(body.lower())
    freq: dict[str, int] = dict(
        Counter(w for w in words if len(w) >= _MIN_WORD_LEN)
    )
    return title, body, freq
