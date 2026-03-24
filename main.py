"""
Entry point for the Web Crawler & Search Engine.

Usage:
    python main.py
"""

import logging
import signal
import sys
import os

# Ensure project root is on the import path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from src.config import LOG_FORMAT, LOG_LEVEL, SERVER_HOST, SERVER_PORT
from src.database import init_db
from src.indexer import ThreadSafeIndex
from src.searcher import Searcher
from src.server import start_server


def main() -> None:
    """Initialise the database, rebuild the index, and start the HTTP server."""
    # Configure logging
    logging.basicConfig(level=getattr(logging, LOG_LEVEL, logging.INFO), format=LOG_FORMAT)
    logger = logging.getLogger("main")

    # Initialise database
    init_db()

    # Build the shared in-memory index (rebuild from DB for resume support)
    index = ThreadSafeIndex()
    index.rebuild_from_db()

    # Create the searcher
    searcher = Searcher(index)

    # Start the HTTP server
    server = start_server(
        host=SERVER_HOST,
        port=SERVER_PORT,
        index=index,
        searcher=searcher,
    )

    # Graceful shutdown on Ctrl+C
    def shutdown(sig: int, frame: object) -> None:
        logger.info("Shutting down...")
        server.shutdown()
        sys.exit(0)

    signal.signal(signal.SIGINT, shutdown)

    logger.info("Web Crawler & Search Engine running at http://%s:%d", SERVER_HOST, SERVER_PORT)
    logger.info("Press Ctrl+C to stop.")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        logger.info("Interrupted — shutting down.")
        server.shutdown()


if __name__ == "__main__":
    main()
