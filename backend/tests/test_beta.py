"""Beta invite gate: token sign/verify, code validation, the require_beta dependency."""

import pytest

from app import beta, config, db


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "t.db")
    db.init_db()
    c = db.connect()
    yield c
    c.close()


def _add_code(conn, code="RALLY-BETA-TEST", max_uses=2, used=0):
    conn.execute(
        "INSERT INTO invite_codes (code, max_uses, used) VALUES (?, ?, ?)",
        (code, max_uses, used),
    )


def test_sign_then_verify_roundtrips(monkeypatch):
    monkeypatch.setattr(config, "INVITE_TOKEN_SECRET", "s3cr3t")
    token = beta.sign_token("RALLY-BETA-TEST")
    assert beta.verify_token(token) is True


def test_verify_rejects_tampered_token(monkeypatch):
    monkeypatch.setattr(config, "INVITE_TOKEN_SECRET", "s3cr3t")
    token = beta.sign_token("RALLY-BETA-TEST")
    assert beta.verify_token(token + "x") is False
    assert beta.verify_token("garbage") is False
    assert beta.verify_token(None) is False


def test_validate_code_consumes_a_use(conn):
    _add_code(conn, "C", max_uses=1, used=0)
    assert beta.validate_code(conn, "C") is True
    assert beta.validate_code(conn, "C") is False   # now exhausted
    assert conn.execute("SELECT used FROM invite_codes WHERE code='C'").fetchone()["used"] == 1


def test_validate_code_unknown_is_false(conn):
    assert beta.validate_code(conn, "NOPE") is False