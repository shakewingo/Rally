"""SQLite access. One connection per request via `get_db`; schema applied on startup."""

import sqlite3
from pathlib import Path

from . import config

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"


def connect() -> sqlite3.Connection:
    # check_same_thread=False: FastAPI enters the get_db dependency and runs the
    # endpoint in potentially different threadpool threads. Each connection is
    # still request-scoped and used sequentially, so this is safe.
    conn = sqlite3.connect(config.DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    conn = connect()
    try:
        conn.executescript(SCHEMA_PATH.read_text())
        conn.commit()
    finally:
        conn.close()


def get_db():
    """FastAPI dependency."""
    conn = connect()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()
