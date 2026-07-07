"""Shared fixtures: isolated DB per test, TestClient with lifespan."""

import pytest
from fastapi.testclient import TestClient

from app import config, db, main


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.db")
    with TestClient(main.app) as c:
        yield c


@pytest.fixture
def conn(tmp_path, monkeypatch):
    """Isolated, schema-initialized SQLite connection for DB-level unit tests."""
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "t.db")
    db.init_db()
    c = db.connect()
    yield c
    c.close()
