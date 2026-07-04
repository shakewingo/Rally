"""Shared fixtures: isolated DB per test, TestClient with lifespan."""

import pytest
from fastapi.testclient import TestClient

from app import config, main


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.db")
    with TestClient(main.app) as c:
        yield c
