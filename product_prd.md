# Product Requirements Document — Web Crawler & Search Engine

## 1. Overview

A self-contained web crawler and search engine that runs entirely on localhost.  
The system exposes two core capabilities — **INDEX** and **SEARCH** — behind a lightweight web UI, backed by a SQLite database.

---

## 2. Functional Requirements

### 2.1 INDEX (Web Crawling)

| Parameter | Description |
|-----------|-------------|
| `origin`  | The seed URL from which crawling starts |
| `k`       | Maximum hop depth from the origin |

**Behaviour:**

1. Accept an `origin` URL and depth `k`.
2. Fetch the page at `origin`, extract all hyperlinks.
3. For each discovered link, recursively crawl up to depth `k` (a link found on the origin page is depth 1, a link found on that page is depth 2, etc.).
4. **Never visit the same URL twice** within a crawl session (maintain an in-memory + persisted visited set).
5. Store every crawled page's metadata and extracted text in SQLite.

**Back-Pressure Controls:**

| Control | Description |
|---------|-------------|
| Max rate (pages/sec) | Configurable upper bound on fetch throughput |
| Bounded queue | Fixed-capacity URL queue; when full, producer threads block until slots free up |
| Concurrent workers | Configurable thread-pool size for parallel fetching |

Back-pressure status (queue depth, active workers, throttle state) must be observable via the UI and available as a system state endpoint.

### 2.2 SEARCH

| Parameter | Description |
|-----------|-------------|
| `query`   | Free-text search string |

**Returns:** A list of triples `(relevant_url, origin_url, depth)`.

**Behaviour:**

1. Parse the query into individual terms.
2. Match terms against the indexed page content stored in SQLite (title, body text, meta description).
3. Rank results by relevance (e.g., term-frequency scoring or simple keyword hit count).
4. **Must work while the indexer is actively crawling** — reads from SQLite concurrently; newly indexed pages appear in search results in near-real-time.

### 2.3 Web UI

A simple, single-page or multi-page web interface served over HTTP that provides:

| Page / Section | Functionality |
|----------------|---------------|
| **Start Crawling** | Form to enter `origin` URL, depth `k`, and optional back-pressure parameters → kicks off an indexing job |
| **Search** | Text input for query → displays results as a list of `(relevant_url, origin_url, depth)` triples |
| **System State** | Live dashboard showing: indexing progress (pages crawled / pages discovered), queue depth, back-pressure status (throttled / normal), active worker count |

The UI communicates with the backend via a JSON REST API.

---

## 3. Non-Functional Requirements

### 3.1 Technology Constraints

| Category | Allowed | Forbidden |
|----------|---------|-----------|
| HTTP fetching | `urllib.request` (stdlib) | `requests`, `httpx`, `scrapy`, `aiohttp` |
| HTML parsing | `html.parser` (stdlib) | `BeautifulSoup`, `lxml`, `selectolax` |
| Concurrency | `threading`, `queue` (stdlib) | `asyncio`, `multiprocessing`, `celery` |
| Storage | `sqlite3` (stdlib) | PostgreSQL, Redis, filesystem-based storage |
| Web server | `http.server` or lightweight stdlib-compatible server | Flask, Django, FastAPI |

### 3.2 Scalability Design

- Designed for large-scale crawls on a **single machine**.
- Thread-pool based concurrency with configurable pool size.
- SQLite WAL mode for concurrent read/write access.
- Bounded memory usage through queue capacity limits.

### 3.3 Resilience (Bonus)

- Crawl state (visited set, URL queue, progress) persisted to SQLite.
- On restart, the system detects incomplete crawl jobs and resumes from last checkpoint.
- Graceful shutdown on `SIGINT` / `Ctrl+C`: drain queue, persist state, close DB.

---

## 4. Architecture

```
┌──────────────────────────────────────────────────┐
│                   Web UI (HTML/JS)               │
│         Start Crawl │ Search │ System State       │
└────────────┬─────────┴────────┴──────────────────┘
             │  HTTP / JSON API
┌────────────▼─────────────────────────────────────┐
│                  HTTP Server                      │
│            (stdlib http.server)                   │
├───────────────┬──────────────┬────────────────────┤
│   /index      │  /search     │  /status           │
└───────┬───────┴──────┬───────┴────────┬───────────┘
        │              │                │
┌───────▼───────┐ ┌────▼─────┐ ┌───────▼──────────┐
│   Crawler     │ │ Searcher │ │  State Manager   │
│  (threading   │ │ (SQLite  │ │  (metrics, queue │
│   + queue)    │ │  reads)  │ │   depth, rates)  │
└───────┬───────┘ └────┬─────┘ └──────────────────┘
        │              │
┌───────▼──────────────▼───────────────────────────┐
│              SQLite Database                      │
│  Tables: pages, crawl_jobs, crawl_queue           │
└──────────────────────────────────────────────────┘
```

### 4.1 Module Breakdown

| Module | Responsibility |
|--------|---------------|
| `crawler.py` | URL fetching, link extraction, BFS/queue management, back-pressure, thread pool |
| `parser.py` | HTML parsing via `html.parser`, text extraction, link extraction |
| `indexer.py` | Writing crawled data into SQLite (pages table, word index) |
| `searcher.py` | Query parsing, relevance matching, result ranking |
| `server.py` | HTTP server, REST API routing, serving static UI files |
| `database.py` | SQLite schema, connection management, migrations |
| `models.py` | Data classes / named tuples for Page, CrawlJob, SearchResult |
| `config.py` | Configuration constants (rate limits, queue size, thread count) |

---

## 5. Database Schema (SQLite)

```sql
-- Crawl job metadata
CREATE TABLE crawl_jobs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    origin_url  TEXT NOT NULL,
    max_depth   INTEGER NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pending',  -- pending, running, completed, interrupted
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Crawled pages
CREATE TABLE pages (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    url         TEXT NOT NULL,
    job_id      INTEGER NOT NULL REFERENCES crawl_jobs(id),
    origin_url  TEXT NOT NULL,
    depth       INTEGER NOT NULL,
    title       TEXT,
    body_text   TEXT,
    crawled_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(url, job_id)
);

-- URL frontier / queue (for resume support)
CREATE TABLE crawl_queue (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id      INTEGER NOT NULL REFERENCES crawl_jobs(id),
    url         TEXT NOT NULL,
    depth       INTEGER NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pending'  -- pending, processing, done, failed
);

-- Visited URLs (deduplication)
CREATE TABLE visited_urls (
    job_id      INTEGER NOT NULL REFERENCES crawl_jobs(id),
    url         TEXT NOT NULL,
    PRIMARY KEY (job_id, url)
);

-- Word index for search
CREATE TABLE word_index (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    word        TEXT NOT NULL,
    page_id     INTEGER NOT NULL REFERENCES pages(id),
    frequency   INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX idx_word ON word_index(word);
CREATE INDEX idx_pages_url ON pages(url);
```

---

## 6. API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/api/index` | Start a new crawl job. Body: `{ "origin": "...", "depth": 3, "max_rate": 5, "queue_size": 1000, "workers": 4 }` |
| `GET`  | `/api/search?q=...` | Search indexed pages. Returns `[{ "relevant_url": "...", "origin_url": "...", "depth": 1 }, ...]` |
| `GET`  | `/api/status` | System state: active jobs, queue depth, pages crawled, back-pressure status |
| `GET`  | `/api/jobs` | List all crawl jobs with their status |
| `POST` | `/api/jobs/{id}/stop` | Gracefully stop a running crawl job |
| `POST` | `/api/jobs/{id}/resume` | Resume an interrupted crawl job |

---

## 7. Evaluation Criteria (from brief)

1. **Scalability** — efficient use of threads, bounded memory, back-pressure.
2. **Attention to detail** — edge cases (malformed URLs, timeouts, encoding), deduplication, error handling.
3. **Architectural sensibility** — clean separation of concerns, modular design, clear interfaces.

---

## 8. Out of Scope

- Multi-machine distributed crawling.
- JavaScript rendering / headless browser.
- User authentication.
- Production deployment (covered separately in `recommendation.md`).
