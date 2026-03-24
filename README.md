# Web Crawler & Search Engine

A self-contained web crawler and search engine that runs on localhost, built entirely with Python's standard library. No external dependencies required.

## Features

- **Recursive Crawling** — Crawl from a seed URL to a configurable depth with BFS traversal
- **Back-Pressure Controls** — Bounded queue, configurable rate limiting (pages/sec), and adjustable worker thread pool
- **Concurrent Search** — Full-text search across crawled pages, works while indexing is still active
- **Real-Time Dashboard** — Monitor active crawlers, pages crawled, queue depth, and back-pressure status
- **Resume Support** — Crawl state persisted to SQLite; resume after interruption without starting over
- **Thread-Safe Design** — Lock-guarded inverted index and SQLite WAL mode for concurrent read/write

## Tech Stack

- **Python 3.12+** (stdlib only)
- `urllib.request` — HTTP fetching
- `html.parser` — HTML parsing and link extraction
- `threading` + `queue` — Concurrency and back-pressure
- `sqlite3` — Persistent storage (WAL mode)
- `http.server` — REST API and static file serving

## Project Structure

```
├── src/
│   ├── config.py       # Configuration constants (rate limits, ports, queue size)
│   ├── models.py       # Data classes: CrawlJob, Page, SearchResult, CrawlStatus
│   ├── database.py     # SQLite schema, connection management, CRUD helpers
│   ├── parser.py       # Two HTMLParser subclasses — link extraction + text extraction
│   ├── crawler.py      # BFS crawl with bounded queue, rate limiter, thread pool
│   ├── indexer.py      # ThreadSafeIndex — lock-guarded inverted index + SQLite persistence
│   ├── searcher.py     # Query parsing, TF + title-bonus scoring, result ranking
│   └── server.py       # HTTP server, REST API routing, static file serving
├── static/
│   ├── index.html      # Single-page web UI with three tabs
│   ├── style.css       # Dark theme with accent glow
│   └── app.js          # Tab switching, form handlers, auto-refreshing dashboard
├── docs/
│   └── assignment_brief.md   # Original assignment requirements
├── product_prd.md      # Product Requirements Document
├── recommendation.md   # Production deployment recommendations
├── AGENTS.md           # AI agent project rules and constraints
└── main.py             # Entry point — starts the server
```

## Getting Started

```bash
# Clone the repository
git clone <repo-url>
cd web-crawler

# Run the server (no dependencies to install)
python main.py

# Open in browser
# http://localhost:8000
```

## Usage

### Start a Crawl

1. Open `http://localhost:8000` in your browser
2. On the **Crawl** tab, enter a seed URL (e.g., `https://books.toscrape.com`)
3. Set the max depth (e.g., `2`), rate limit, worker count, and queue size
4. Click **Start Crawl**

### Search

1. Switch to the **Search** tab
2. Enter a query (e.g., `books`, `travel`, `price`)
3. Results are displayed as `(relevant_url, origin_url, depth)` triples, ranked by relevance score

### Monitor System State

- The **Dashboard** tab shows real-time metrics: active crawlers, pages crawled, pages discovered, queue depth, active workers, and back-pressure status
- Dashboard auto-refreshes while crawlers are running

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/api/crawl` | Start a new crawl job |
| `GET` | `/api/search?q=...` | Search indexed pages |
| `GET` | `/api/status` | System state and metrics |
| `GET` | `/api/jobs` | List all crawl jobs |

## Architecture Overview

The system follows a modular design with clear separation of concerns:

- **Crawler** performs BFS traversal using a thread pool. A bounded `queue.Queue` provides natural back-pressure — when the queue is full, producer threads block. A token-bucket rate limiter caps fetch throughput.
- **Indexer** maintains an in-memory inverted index (word → list of page references) guarded by `threading.Lock`. On each page crawl, the index is updated atomically and persisted to SQLite.
- **Searcher** reads from the inverted index concurrently with the crawler. It scores results using term frequency with a title-match bonus and returns sorted triples.
- **Database** uses SQLite in WAL mode, enabling concurrent reads during writes. Crawl state (queue, visited set) is persisted for resume capability.
- **Server** is a stdlib `http.server` instance that routes API requests and serves static files for the web UI.

