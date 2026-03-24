"""
Crawler — BFS web crawler with back-pressure, rate limiting, and bounded queue.

Uses ONLY urllib.request for HTTP and the parser module (html.parser) for
link/text extraction.  Runs worker threads via threading + queue.Queue.
"""

import logging
import queue
import threading
import time
import urllib.error
import urllib.request
from typing import Optional
from urllib.parse import urlparse

from src import database as db
from src.config import (
    DEFAULT_MAX_DEPTH,
    DEFAULT_MAX_QUEUE_SIZE,
    DEFAULT_MAX_RATE,
    DEFAULT_WORKER_COUNT,
    FETCH_TIMEOUT,
    USER_AGENT,
)
from src.indexer import ThreadSafeIndex
from src.parser import extract_links, extract_text

logger = logging.getLogger(__name__)


class CrawlTask:
    """Represents one URL to be fetched."""

    __slots__ = ("url", "depth")

    def __init__(self, url: str, depth: int) -> None:
        self.url = url
        self.depth = depth


class Crawler:
    """
    BFS web crawler with configurable back-pressure controls.

    Back-pressure mechanisms:
      1. Bounded queue  — ``queue.Queue(maxsize)`` blocks producers when full.
      2. Rate limiter   — enforces a maximum number of fetches per second.
      3. Worker pool    — fixed number of consumer threads.

    Status fields (all thread-safe reads via properties):
      - pages_crawled, pages_discovered, queue_depth, is_throttled, active_workers
    """

    def __init__(
        self,
        index: ThreadSafeIndex,
        origin_url: str,
        max_depth: int = DEFAULT_MAX_DEPTH,
        max_queue_size: int = DEFAULT_MAX_QUEUE_SIZE,
        max_rate: float = DEFAULT_MAX_RATE,
        num_workers: int = DEFAULT_WORKER_COUNT,
        job_id: Optional[int] = None,
    ) -> None:
        self._index = index
        self._origin_url = origin_url
        self._max_depth = max_depth
        self._max_rate = max_rate
        self._num_workers = num_workers

        # ── Work queue (bounded → back-pressure) ─────────────────────────
        self._queue: queue.Queue[Optional[CrawlTask]] = queue.Queue(
            maxsize=max_queue_size
        )

        # ── Visited set (thread-safe) ────────────────────────────────────
        self._visited: set[str] = set()
        self._visited_lock = threading.Lock()

        # ── Stats ────────────────────────────────────────────────────────
        self._pages_crawled = 0
        self._pages_discovered = 0
        self._active_workers = 0
        self._is_throttled = False
        self._stats_lock = threading.Lock()

        # ── Rate limiter state ───────────────────────────────────────────
        self._rate_lock = threading.Lock()
        self._last_fetch_time: float = 0.0
        self._min_interval: float = (1.0 / max_rate) if max_rate > 0 else 0.0

        # ── Control ──────────────────────────────────────────────────────
        self._stop_event = threading.Event()
        self._workers: list[threading.Thread] = []
        self._coordinator: Optional[threading.Thread] = None
        self._job_id: Optional[int] = job_id

    # ── Public properties ─────────────────────────────────────────────────

    @property
    def job_id(self) -> Optional[int]:
        """The database job ID for this crawl."""
        return self._job_id

    @property
    def pages_crawled(self) -> int:
        """Number of pages successfully fetched and indexed."""
        with self._stats_lock:
            return self._pages_crawled

    @property
    def pages_discovered(self) -> int:
        """Total number of unique URLs discovered (not necessarily fetched)."""
        with self._stats_lock:
            return self._pages_discovered

    @property
    def queue_depth(self) -> int:
        """Approximate number of items in the work queue."""
        return self._queue.qsize()

    @property
    def active_workers(self) -> int:
        """Number of worker threads currently fetching a page."""
        with self._stats_lock:
            return self._active_workers

    @property
    def is_throttled(self) -> bool:
        """Whether the rate limiter is currently delaying requests."""
        with self._stats_lock:
            return self._is_throttled

    @property
    def is_running(self) -> bool:
        """Whether the crawl is still active."""
        return not self._stop_event.is_set()

    def get_status(self) -> dict:
        """Return a snapshot of the crawler status as a dict."""
        return {
            "job_id": self._job_id,
            "origin_url": self._origin_url,
            "status": "running" if self.is_running else "stopped",
            "pages_crawled": self.pages_crawled,
            "pages_discovered": self.pages_discovered,
            "queue_depth": self.queue_depth,
            "active_workers": self.active_workers,
            "is_throttled": self.is_throttled,
            "max_depth": self._max_depth,
        }

    # ── Lifecycle ─────────────────────────────────────────────────────────

    def start(self) -> None:
        """Start the crawl in a background coordinator thread."""
        if self._job_id is None:
            self._job_id = db.create_job(self._origin_url, self._max_depth)

        self._coordinator = threading.Thread(
            target=self._run, name=f"crawl-coordinator-{self._job_id}", daemon=True
        )
        self._coordinator.start()
        logger.info(
            "Crawler started: job=%s origin=%s depth=%d workers=%d rate=%.1f queue_max=%d",
            self._job_id, self._origin_url, self._max_depth,
            self._num_workers, self._max_rate, self._queue.maxsize,
        )

    def stop(self) -> None:
        """Request a graceful stop — workers drain the queue then exit."""
        logger.info("Stop requested for job %s", self._job_id)
        self._stop_event.set()
        # Persist remaining queue for resume
        self._persist_state()

    def join(self, timeout: Optional[float] = None) -> None:
        """Wait for the coordinator thread to finish."""
        if self._coordinator:
            self._coordinator.join(timeout=timeout)

    def resume(self, job_id: int) -> None:
        """Resume an interrupted crawl job from persisted state."""
        self._job_id = job_id
        job = db.get_job(job_id)
        if not job:
            logger.error("Job %d not found", job_id)
            return

        self._origin_url = job["origin_url"]
        self._max_depth = job["max_depth"]

        # Reload visited set
        self._visited = db.load_visited_urls(job_id)
        logger.info("Resumed %d visited URLs", len(self._visited))

        # Reload queue
        items = db.load_queue_items(job_id)
        for url, depth in items:
            self._queue.put(CrawlTask(url, depth))
        logger.info("Resumed %d queue items", len(items))

        with self._stats_lock:
            self._pages_crawled = job.get("pages_crawled", 0)
            self._pages_discovered = job.get("pages_discovered", 0)

        db.update_job_status(job_id, "running")
        self._stop_event.clear()

        self._coordinator = threading.Thread(
            target=self._run_workers, name=f"crawl-resume-{job_id}", daemon=True
        )
        self._coordinator.start()

    # ── Internal ──────────────────────────────────────────────────────────

    def _run(self) -> None:
        """Coordinator: seed the queue, spawn workers, wait for completion."""
        try:
            # Seed the queue with the origin URL
            self._enqueue(self._origin_url, 0)
            self._run_workers()
        except Exception:
            logger.exception("Crawler coordinator failed for job %s", self._job_id)
        finally:
            status = "completed" if not self._stop_event.is_set() else "interrupted"
            db.update_job_status(
                self._job_id, status,  # type: ignore[arg-type]
                pages_crawled=self.pages_crawled,
                pages_discovered=self.pages_discovered,
            )
            logger.info("Crawler finished: job=%s status=%s crawled=%d discovered=%d",
                        self._job_id, status, self.pages_crawled, self.pages_discovered)

    def _run_workers(self) -> None:
        """Spawn worker threads and wait for the queue to drain."""
        for i in range(self._num_workers):
            t = threading.Thread(
                target=self._worker, name=f"crawl-worker-{self._job_id}-{i}", daemon=True
            )
            t.start()
            self._workers.append(t)

        # Wait for queue to drain
        self._queue.join()

        # Send poison pills
        for _ in self._workers:
            self._queue.put(None)
        for t in self._workers:
            t.join(timeout=5)
        self._workers.clear()

    def _worker(self) -> None:
        """Worker loop: fetch tasks from queue and process them."""
        while not self._stop_event.is_set():
            try:
                task = self._queue.get(timeout=1)
            except queue.Empty:
                continue

            if task is None:
                self._queue.task_done()
                break

            with self._stats_lock:
                self._active_workers += 1

            try:
                self._process(task)
            except Exception:
                logger.exception("Error processing %s", task.url)
            finally:
                with self._stats_lock:
                    self._active_workers -= 1
                self._queue.task_done()

    def _process(self, task: CrawlTask) -> None:
        """Fetch a URL, extract content, index it, and enqueue child links."""
        self._rate_limit()

        html = self._fetch(task.url)
        if html is None:
            return

        # Extract text and links
        title, body_text, word_freq = extract_text(html)
        links = extract_links(html, task.url)

        # Index the page
        self._index.add_page(
            url=task.url,
            origin_url=self._origin_url,
            depth=task.depth,
            title=title,
            body_text=body_text,
            words=word_freq,
            job_id=self._job_id,  # type: ignore[arg-type]
        )
        db.mark_visited(self._job_id, task.url)  # type: ignore[arg-type]

        with self._stats_lock:
            self._pages_crawled += 1

        # Periodically update DB counters
        if self._pages_crawled % 10 == 0:
            db.update_job_status(
                self._job_id, "running",  # type: ignore[arg-type]
                pages_crawled=self.pages_crawled,
                pages_discovered=self.pages_discovered,
            )

        # Enqueue child links (up to max depth)
        if task.depth < self._max_depth:
            for link in links:
                if not self._stop_event.is_set():
                    self._enqueue(link, task.depth + 1)

    def _enqueue(self, url: str, depth: int) -> None:
        """Add a URL to the queue if not already visited."""
        normalised = self._normalise_url(url)
        with self._visited_lock:
            if normalised in self._visited:
                return
            self._visited.add(normalised)

        with self._stats_lock:
            self._pages_discovered += 1

        try:
            self._queue.put(CrawlTask(normalised, depth), timeout=5)
        except queue.Full:
            logger.warning("Queue full — dropping %s", normalised)

    def _fetch(self, url: str) -> Optional[str]:
        """Fetch a URL and return the response body as a string, or None on error."""
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT) as resp:
                # Only process HTML
                content_type = resp.headers.get("Content-Type", "")
                if "text/html" not in content_type and "text/xhtml" not in content_type:
                    logger.debug("Skipping non-HTML: %s (%s)", url, content_type)
                    return None
                charset = resp.headers.get_content_charset() or "utf-8"
                return resp.read().decode(charset, errors="replace")
        except (urllib.error.URLError, urllib.error.HTTPError, OSError, ValueError) as exc:
            logger.warning("Fetch failed for %s: %s", url, exc)
            return None

    def _rate_limit(self) -> None:
        """Block the calling thread to enforce the configured max rate."""
        if self._min_interval <= 0:
            return
        with self._rate_lock:
            now = time.monotonic()
            elapsed = now - self._last_fetch_time
            if elapsed < self._min_interval:
                wait = self._min_interval - elapsed
                with self._stats_lock:
                    self._is_throttled = True
                time.sleep(wait)
                with self._stats_lock:
                    self._is_throttled = False
            self._last_fetch_time = time.monotonic()

    def _persist_state(self) -> None:
        """Persist remaining queue items for resume capability."""
        items: list[tuple[str, int]] = []
        while not self._queue.empty():
            try:
                task = self._queue.get_nowait()
                if task is not None:
                    items.append((task.url, task.depth))
                self._queue.task_done()
            except queue.Empty:
                break
        if items and self._job_id:
            db.save_queue_items(self._job_id, items)
            logger.info("Persisted %d queue items for job %d", len(items), self._job_id)

    @staticmethod
    def _normalise_url(url: str) -> str:
        """Normalise a URL by stripping trailing slashes and fragments."""
        parsed = urlparse(url)
        path = parsed.path.rstrip("/") or "/"
        normalised = parsed._replace(fragment="", path=path)
        return normalised.geturl()
