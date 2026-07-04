"""DB connection behavior under FastAPI's threading model."""

from concurrent.futures import ThreadPoolExecutor

from app import config, db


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
