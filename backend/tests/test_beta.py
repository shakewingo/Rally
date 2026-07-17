"""Beta invite gate: token sign/verify, code validation, the require_beta
dependency, and get_current_user_id identity resolution."""

import pytest
from fastapi.testclient import TestClient

from app import beta, config, db, main


@pytest.fixture
def conn(tmp_path, monkeypatch):
    """Control DB connection — invite_codes lives here, not in a per-user DB."""
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "t.db")
    db.init_control_db()
    c = db.connect_control()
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


def test_validate_code_claims_once_then_allows_repeat_login(conn):
    """First validation claims the code (gated by max_uses); later validations
    of the SAME code must also succeed — once claimed, a code is a permanent
    password for that identity (multi-device login), not a redemption budget
    that runs out after one use."""
    _add_code(conn, "C", max_uses=1, used=0)
    assert beta.validate_code(conn, "C") is True     # first claim
    assert conn.execute("SELECT used FROM invite_codes WHERE code='C'").fetchone()["used"] == 1
    assert beta.validate_code(conn, "C") is True      # repeat login, e.g. a second device
    assert beta.validate_code(conn, "C") is True      # and again
    assert conn.execute("SELECT used FROM invite_codes WHERE code='C'").fetchone()["used"] == 1


def test_validate_code_unknown_is_false(conn):
    assert beta.validate_code(conn, "NOPE") is False


def test_validate_code_never_claimed_cannot_use_repeat_login_fallback(conn):
    """A code that was never successfully claimed (used=0) must not be let in
    by the repeat-login fallback, even though its row exists."""
    _add_code(conn, "D", max_uses=0, used=0)  # inserted un-claimable
    assert beta.validate_code(conn, "D") is False


def test_validate_code_rejects_dev_user_id_even_if_present(conn, monkeypatch):
    """Even if a row with code=DEV_USER_ID exists (e.g. inserted by mistake),
    it must never validate — that identity is reserved."""
    monkeypatch.setattr(config, "DEV_USER_ID", "local")
    _add_code(conn, "local", max_uses=1, used=0)
    assert beta.validate_code(conn, "local") is False


class _FakeRequest:
    """Minimal stand-in for fastapi.Request — get_current_user_id only reads .cookies."""

    def __init__(self, cookies: dict):
        self.cookies = cookies


def test_get_current_user_id_returns_dev_id_when_gate_disabled(monkeypatch):
    monkeypatch.setattr(config, "BETA_GATE_ENABLED", False)
    assert beta.get_current_user_id(_FakeRequest({})) == config.DEV_USER_ID


def test_get_current_user_id_returns_code_from_valid_cookie(monkeypatch):
    monkeypatch.setattr(config, "BETA_GATE_ENABLED", True)
    monkeypatch.setattr(config, "INVITE_TOKEN_SECRET", "s3cr3t")
    token = beta.sign_token("RALLY-BETA-TEST")
    req = _FakeRequest({beta.COOKIE_NAME: token})
    assert beta.get_current_user_id(req) == "RALLY-BETA-TEST"


def test_get_current_user_id_falls_back_when_cookie_missing(monkeypatch):
    monkeypatch.setattr(config, "BETA_GATE_ENABLED", True)
    assert beta.get_current_user_id(_FakeRequest({})) == config.DEV_USER_ID


def test_get_current_user_id_falls_back_when_cookie_tampered(monkeypatch):
    monkeypatch.setattr(config, "BETA_GATE_ENABLED", True)
    monkeypatch.setattr(config, "INVITE_TOKEN_SECRET", "s3cr3t")
    token = beta.sign_token("RALLY-BETA-TEST") + "x"
    req = _FakeRequest({beta.COOKIE_NAME: token})
    assert beta.get_current_user_id(req) == config.DEV_USER_ID


@pytest.fixture
def gated_client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "users")
    monkeypatch.setattr(config, "BETA_GATE_ENABLED", True)
    monkeypatch.setattr(config, "INVITE_TOKEN_SECRET", "s3cr3t")
    with TestClient(main.app) as c:
        c.app.state  # touch to ensure lifespan ran (control db init)
        conn = db.connect_control()
        conn.execute("INSERT INTO invite_codes (code, max_uses, used) VALUES ('GOOD', 1, 0)")
        conn.commit()
        conn.close()
        yield c


def test_gated_endpoint_403_without_cookie(gated_client):
    assert gated_client.get("/api/patterns").status_code == 403


def test_health_is_never_gated(gated_client):
    assert gated_client.get("/api/health").status_code == 200


def test_health_mt_is_gated(gated_client):
    assert gated_client.get("/api/health/mt").status_code == 403


def test_validate_bad_code_403(gated_client):
    assert gated_client.post("/api/invite/validate", json={"code": "NOPE"}).status_code == 403


def test_validate_good_code_sets_cookie_and_unlocks(gated_client):
    r = gated_client.post("/api/invite/validate", json={"code": "GOOD"})
    assert r.status_code == 200 and r.json() == {"ok": True}
    # TestClient persists the Set-Cookie; the next request should pass the gate.
    assert gated_client.get("/api/patterns").status_code == 200


def test_admin_usage_shape(gated_client):
    # unlock first
    gated_client.post("/api/invite/validate", json={"code": "GOOD"})
    body = gated_client.get("/api/admin/usage").json()
    assert set(body) == {"used", "budget", "date"}


def test_two_invite_codes_get_isolated_data(gated_client, monkeypatch):
    from app import config

    conn = db.connect_control()
    conn.execute("INSERT INTO invite_codes (code, max_uses, used) VALUES ('OTHER', 1, 0)")
    conn.commit()
    conn.close()

    # Log in as GOOD, create a session.
    gated_client.post("/api/invite/validate", json={"code": "GOOD"})
    r = gated_client.post("/api/sessions", json={"note": "GOOD's private note"})
    assert r.status_code == 201
    assert len(gated_client.get("/api/sessions").json()) == 1

    # Log in as OTHER (a fresh client without GOOD's cookie) — must see nothing.
    other_client = TestClient(main.app, cookies={})
    r = other_client.post("/api/invite/validate", json={"code": "OTHER"})
    assert r.status_code == 200
    assert other_client.get("/api/sessions").json() == []

    # GOOD's data is still there and still only visible to GOOD.
    assert len(gated_client.get("/api/sessions").json()) == 1
