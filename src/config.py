"""
Configuration constants for the web crawler & search engine.

All tunable parameters are centralised here to avoid magic numbers
scattered across the codebase.
"""

# ── Server ────────────────────────────────────────────────────────────────
SERVER_HOST: str = "localhost"
SERVER_PORT: int = 8000

# ── Crawler defaults ─────────────────────────────────────────────────────
DEFAULT_MAX_DEPTH: int = 2
DEFAULT_WORKER_COUNT: int = 4
DEFAULT_MAX_QUEUE_SIZE: int = 1000
DEFAULT_MAX_RATE: float = 5.0          # pages per second (0 = unlimited)
FETCH_TIMEOUT: int = 10               # seconds per HTTP request
USER_AGENT: str = "WebCrawler/1.0 (University Project)"

# ── Database ──────────────────────────────────────────────────────────────
DATABASE_PATH: str = "crawler.db"

# ── Search ────────────────────────────────────────────────────────────────
TITLE_MATCH_BONUS: float = 3.0        # multiplier for terms found in title
MAX_SEARCH_RESULTS: int = 100

# ── Logging ───────────────────────────────────────────────────────────────
LOG_LEVEL: str = "INFO"
LOG_FORMAT: str = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
