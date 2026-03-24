# AGENTS.md — Project Rules & Constraints

## Language & Runtime

- **Python 3.12+** required.
- Type hints on **all** function signatures.
- Docstrings on **all** public methods and classes.

## Allowed Libraries (stdlib only for core work)

| Category | Allowed | Forbidden |
|----------|---------|-----------|
| HTTP fetching | `urllib.request`, `urllib.parse`, `urllib.error` | `requests`, `httpx`, `aiohttp`, `scrapy` |
| HTML parsing | `html.parser` | `BeautifulSoup` (`bs4`), `lxml`, `selectolax`, `pyquery` |
| Concurrency | `threading`, `queue` | `asyncio`, `multiprocessing`, `celery`, `concurrent.futures` |
| Storage | `sqlite3` | Any external DB driver, Redis, filesystem-as-DB |
| Web server | `http.server`, `json`, `urllib.parse` | Flask, Django, FastAPI, Bottle, Tornado |
| Other stdlib | `re`, `logging`, `dataclasses`, `typing`, `os`, `sys`, `signal`, `time`, `hashlib`, `collections` | Any pip-installable package for core functionality |

## Architecture

The project **must** follow a modular architecture with clear separation of concerns:

```
src/
├── crawler.py      # URL fetching, BFS traversal, thread pool, back-pressure
├── parser.py       # HTML parsing via html.parser, link & text extraction
├── indexer.py      # Write crawled data to SQLite
├── searcher.py     # Query parsing, relevance matching, result ranking
├── server.py       # HTTP server, REST API routing, static file serving
├── database.py     # SQLite schema, connection management, WAL mode
├── models.py       # Data classes (Page, CrawlJob, SearchResult, etc.)
└── config.py       # Configuration constants
static/
├── index.html      # Web UI
├── style.css       # Styles
└── app.js          # Frontend logic
```

## Code Style

- Use `logging` module (not `print`) for all diagnostic output.
- Constants in `config.py`, not magic numbers scattered in code.
- All database access goes through `database.py`.
- Thread-safe patterns: use `queue.Queue` for work distribution, `threading.Lock` for shared state.

## Testing

- Tests may use `unittest` (stdlib).
- No pytest or third-party test frameworks required, but allowed if desired.

## Git

- Commit messages: imperative mood, concise.
- `.gitignore` must exclude `*.db`, `__pycache__/`, `.venv/`.
