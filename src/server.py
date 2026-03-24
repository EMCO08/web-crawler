"""
HTTP server — REST API and static file serving.

Uses only ``http.server`` from the standard library.
"""

import json
import logging
import os
import threading
from http.server import HTTPServer, SimpleHTTPRequestHandler
from typing import Any, Optional
from urllib.parse import parse_qs, urlparse

from src import database as db
from src.config import (
    DEFAULT_MAX_DEPTH,
    DEFAULT_MAX_QUEUE_SIZE,
    DEFAULT_MAX_RATE,
    DEFAULT_WORKER_COUNT,
    SERVER_HOST,
    SERVER_PORT,
)
from src.crawler import Crawler
from src.indexer import ThreadSafeIndex
from src.searcher import Searcher

logger = logging.getLogger(__name__)

# ── Shared state set up by ``start_server`` ───────────────────────────────
_index: Optional[ThreadSafeIndex] = None
_searcher: Optional[Searcher] = None
_crawlers: dict[int, Crawler] = {}          # job_id -> Crawler
_crawlers_lock = threading.Lock()

# Resolve static directory (project_root/static)
_STATIC_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static")


class _RequestHandler(SimpleHTTPRequestHandler):
    """Routes requests to API handlers or serves static files."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        # Serve files from the static/ directory
        super().__init__(*args, directory=_STATIC_DIR, **kwargs)

    # ── Routing ───────────────────────────────────────────────────────────

    def do_GET(self) -> None:
        """Handle GET requests."""
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/api/search":
            self._handle_search(parsed.query)
        elif path == "/api/status":
            self._handle_status()
        elif path == "/api/jobs":
            self._handle_jobs()
        else:
            # Serve static files; default to index.html
            if path == "/":
                self.path = "/index.html"
            super().do_GET()

    def do_POST(self) -> None:
        """Handle POST requests."""
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/api/index":
            self._handle_index()
        elif path.startswith("/api/jobs/") and path.endswith("/stop"):
            self._handle_stop(path)
        elif path.startswith("/api/jobs/") and path.endswith("/resume"):
            self._handle_resume(path)
        else:
            self._respond(404, {"error": "Not found"})

    # Suppress default access log (we use logging module)
    def log_message(self, format: str, *args: Any) -> None:
        """Route access logs through the logging module."""
        logger.debug(format, *args)

    # ── API handlers ──────────────────────────────────────────────────────

    def _handle_index(self) -> None:
        """POST /api/index — start a new crawl job."""
        body = self._read_body()
        if body is None:
            return

        origin = body.get("origin", "").strip()
        if not origin:
            self._respond(400, {"error": "Missing 'origin' URL"})
            return

        depth = int(body.get("depth", DEFAULT_MAX_DEPTH))
        max_rate = float(body.get("max_rate", DEFAULT_MAX_RATE))
        queue_size = int(body.get("queue_size", DEFAULT_MAX_QUEUE_SIZE))
        workers = int(body.get("workers", DEFAULT_WORKER_COUNT))

        crawler = Crawler(
            index=_index,  # type: ignore[arg-type]
            origin_url=origin,
            max_depth=depth,
            max_rate=max_rate,
            max_queue_size=queue_size,
            num_workers=workers,
        )
        crawler.start()

        with _crawlers_lock:
            _crawlers[crawler.job_id] = crawler  # type: ignore[index]

        self._respond(200, {
            "message": "Crawl started",
            "job_id": crawler.job_id,
        })

    def _handle_search(self, query_string: str) -> None:
        """GET /api/search?q=... — search indexed pages."""
        params = parse_qs(query_string)
        q = params.get("q", [""])[0].strip()
        if not q:
            self._respond(400, {"error": "Missing query parameter 'q'"})
            return

        results = _searcher.search_detailed(q)  # type: ignore[union-attr]
        self._respond(200, {"query": q, "results": results, "count": len(results)})

    def _handle_status(self) -> None:
        """GET /api/status — system overview."""
        statuses = []
        with _crawlers_lock:
            for crawler in _crawlers.values():
                statuses.append(crawler.get_status())
        self._respond(200, {"active_crawlers": statuses})

    def _handle_jobs(self) -> None:
        """GET /api/jobs — list all crawl jobs from the database."""
        jobs = db.get_all_jobs()
        # Attach live status for running crawlers
        with _crawlers_lock:
            for job in jobs:
                if job["id"] in _crawlers:
                    live = _crawlers[job["id"]].get_status()
                    job.update({
                        "queue_depth": live["queue_depth"],
                        "active_workers": live["active_workers"],
                        "is_throttled": live["is_throttled"],
                        "pages_crawled": live["pages_crawled"],
                        "pages_discovered": live["pages_discovered"],
                    })
        self._respond(200, {"jobs": jobs})

    def _handle_stop(self, path: str) -> None:
        """POST /api/jobs/{id}/stop — stop a running crawl."""
        job_id = self._extract_job_id(path)
        if job_id is None:
            return
        with _crawlers_lock:
            crawler = _crawlers.get(job_id)
        if crawler is None:
            self._respond(404, {"error": f"No active crawler for job {job_id}"})
            return
        crawler.stop()
        db.update_job_status(job_id, "stopped",
                            pages_crawled=crawler.pages_crawled,
                            pages_discovered=crawler.pages_discovered)
        self._respond(200, {"message": f"Job {job_id} stopped"})

    def _handle_resume(self, path: str) -> None:
        """POST /api/jobs/{id}/resume — resume an interrupted crawl."""
        job_id = self._extract_job_id(path)
        if job_id is None:
            return
        job = db.get_job(job_id)
        if not job:
            self._respond(404, {"error": f"Job {job_id} not found"})
            return
        if job["status"] not in ("interrupted", "stopped"):
            self._respond(400, {"error": f"Job {job_id} is not resumable (status={job['status']})"})
            return

        crawler = Crawler(
            index=_index,  # type: ignore[arg-type]
            origin_url=job["origin_url"],
            max_depth=job["max_depth"],
        )
        crawler.resume(job_id)
        with _crawlers_lock:
            _crawlers[job_id] = crawler
        self._respond(200, {"message": f"Job {job_id} resumed"})

    # ── Helpers ───────────────────────────────────────────────────────────

    def _read_body(self) -> Optional[dict]:
        """Read and parse a JSON request body."""
        try:
            length = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(length)
            return json.loads(raw) if raw else {}
        except (json.JSONDecodeError, ValueError):
            self._respond(400, {"error": "Invalid JSON body"})
            return None

    def _respond(self, status: int, data: Any) -> None:
        """Send a JSON response."""
        body = json.dumps(data, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _extract_job_id(self, path: str) -> Optional[int]:
        """Extract the job ID from a path like /api/jobs/42/stop."""
        parts = path.strip("/").split("/")
        try:
            return int(parts[2])
        except (IndexError, ValueError):
            self._respond(400, {"error": "Invalid job ID"})
            return None


def start_server(
    host: str = SERVER_HOST,
    port: int = SERVER_PORT,
    index: Optional[ThreadSafeIndex] = None,
    searcher: Optional[Searcher] = None,
) -> HTTPServer:
    """
    Initialise shared state and start the HTTP server.

    Returns the HTTPServer instance (call serve_forever() on it).
    """
    global _index, _searcher

    if index is None:
        index = ThreadSafeIndex()
    if searcher is None:
        searcher = Searcher(index)

    _index = index
    _searcher = searcher

    server = HTTPServer((host, port), _RequestHandler)
    logger.info("Server listening on http://%s:%d", host, port)
    return server
