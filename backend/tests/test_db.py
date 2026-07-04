"""DB connection behavior: threading model and schema migration."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor

from app import config, db


def test_init_db_adds_columns_missing_from_an_existing_db(tmp_path, monkeypatch):
    """CREATE TABLE IF NOT EXISTS is a no-op on an existing table, so columns
    added to schema.sql after a DB was first created must be backfilled by an
    explicit migration. Reproduces the production 500 (no such column:
    ingest_model) seen against a Day-0 rally.db."""
    db_path = tmp_path / "old.db"
    monkeypatch.setattr(config, "DB_PATH", db_path)

    # Simulate a stale Day-0 database: sessions without ingest_model,
    # patterns without evidence_json.
    old = sqlite3.connect(db_path)
    old.executescript(
        """
        CREATE TABLE sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            raw_note TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending'
        );
        CREATE TABLE patterns (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            statement TEXT NOT NULL,
            dimension TEXT NOT NULL
        );
        """
    )
    old.commit()
    old.close()

    db.init_db()

    conn = db.connect()
    try:
        session_cols = {r[1] for r in conn.execute("PRAGMA table_info(sessions)")}
        pattern_cols = {r[1] for r in conn.execute("PRAGMA table_info(patterns)")}
        assert "ingest_model" in session_cols
        assert "evidence_json" in pattern_cols
        # And the column is actually writable (the exact op that 500'd).
        conn.execute(
            "INSERT INTO sessions (raw_note, ingest_model) VALUES ('n', 'qwen3.7-plus')"
        )
    finally:
        conn.close()


def test_connection_usable_from_another_thread(tmp_path, monkeypatch):
    """FastAPI may enter a sync dependency and run the endpoint in different
    threadpool threads, so a request-scoped connection must survive crossing
    threads (uvicorn logged sqlite3.ProgrammingError 500s without this)."""
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.db")
    db.init_db()
    conn = db.connect()
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            rows = pool.submit(
                lambda: conn.execute("SELECT value FROM meta").fetchall()
            ).result()
        assert rows
    finally:
        conn.close()
