"""
Data classes used across the web crawler & search engine.
"""

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class CrawlJob:
    """Represents a single crawl job initiated by the user."""

    id: int = 0
    origin_url: str = ""
    max_depth: int = 2
    status: str = "pending"            # pending | running | completed | interrupted | stopped
    pages_crawled: int = 0
    pages_discovered: int = 0
    created_at: str = ""
    updated_at: str = ""

    # Runtime-only fields (not persisted directly)
    queue_depth: int = 0
    active_workers: int = 0
    is_throttled: bool = False


@dataclass
class Page:
    """A single crawled page."""

    id: int = 0
    url: str = ""
    job_id: int = 0
    origin_url: str = ""
    depth: int = 0
    title: str = ""
    body_text: str = ""
    crawled_at: str = ""


@dataclass
class SearchResult:
    """A single search result triple."""

    relevant_url: str = ""
    origin_url: str = ""
    depth: int = 0
    score: float = 0.0


@dataclass
class CrawlStatus:
    """Snapshot of current crawler state for the dashboard."""

    job_id: int = 0
    origin_url: str = ""
    status: str = "pending"
    pages_crawled: int = 0
    pages_discovered: int = 0
    queue_depth: int = 0
    active_workers: int = 0
    is_throttled: bool = False
    max_depth: int = 0
