"""DB connection behavior: threading model, schema migration, per-user/control split."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor

from app import config, db


def test_init_db_adds_columns_missing_from_an_existing_db(tmp_path, monkeypatch):
    """CREATE TABLE IF NOT EXISTS is a no-op on an existing table, so columns
    added to schema.sql after a DB was first created must be backfilled by an
    explicit migration. Reproduces the production 500 (no such column:
    ingest_model) seen against a Day-0 rally.db."""
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    db_path = db.user_db_path(config.DEV_USER_ID)
    db_path.parent.mkdir(parents=True, exist_ok=True)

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

    db.init_db(config.DEV_USER_ID)

    conn = db.connect(config.DEV_USER_ID)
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
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    db.init_db(config.DEV_USER_ID)
    conn = db.connect(config.DEV_USER_ID)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            rows = pool.submit(
                lambda: conn.execute("SELECT value FROM meta").fetchall()
            ).result()
        assert rows
    finally:
        conn.close()


def test_two_users_get_separate_files(tmp_path, monkeypatch):
    """Two different user_ids must resolve to two different DB files, and
    writing a session to one must not appear in the other."""
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    db.init_db("alice")
    db.init_db("bob")

    alice_conn = db.connect("alice")
    alice_conn.execute("INSERT INTO sessions (raw_note, status) VALUES ('alice note', 'ingested')")
    alice_conn.commit()
    alice_conn.close()

    bob_conn = db.connect("bob")
    try:
        assert bob_conn.execute("SELECT COUNT(*) AS n FROM sessions").fetchone()["n"] == 0
    finally:
        bob_conn.close()

    assert db.user_db_path("alice") != db.user_db_path("bob")


def test_user_db_path_sanitizes_unsafe_characters(tmp_path, monkeypatch):
    """An invite code (or anything derived from user input) must never let a
    path-traversal character escape DATA_DIR."""
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    path = db.user_db_path("../../etc/passwd")
    assert path.parent == tmp_path
    assert ".." not in path.name
    assert "/" not in path.name


def test_user_db_path_avoids_collisions_after_sanitization(tmp_path, monkeypatch):
    """Two different raw user_ids that sanitize to the same slug must still
    resolve to different files — otherwise two invite codes could share a DB."""
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    assert db.user_db_path("RALLY.BETA") != db.user_db_path("RALLY_BETA")
    assert db.user_db_path("A/B") != db.user_db_path("A B")


def test_control_db_holds_only_invite_codes(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "control.db")
    db.init_control_db()
    conn = db.connect_control()
    try:
        tables = {
            r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        assert tables == {"invite_codes"}
    finally:
        conn.close()
