"""Shared fixtures: isolated DB per test, TestClient with lifespan."""

import pytest
from fastapi.testclient import TestClient

from app import config, db, main


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "control.db")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    with TestClient(main.app) as c:
        yield c


@pytest.fixture
def conn(tmp_path, monkeypatch):
    """Isolated, schema-initialized SQLite connection for DB-level unit tests."""
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    db.init_db(config.DEV_USER_ID)
    c = db.connect(config.DEV_USER_ID)
    yield c
    c.close()
