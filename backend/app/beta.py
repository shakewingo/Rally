"""Beta access control (beta launch §2.1).

A minimal invite-code gate. Codes live in the `invite_codes` table (inserted
manually). On successful validation the client receives a signed `rally_beta`
cookie; `require_beta` verifies it on protected routes. Tokens are signed with
the stdlib hmac — no extra dependency. The whole gate is inert unless
`config.BETA_GATE_ENABLED` is set, so dev and tests are unaffected by default.
"""

import hashlib
import hmac
import sqlite3

from fastapi import HTTPException, Request

from . import config

COOKIE_NAME = "rally_beta"


def sign_token(code: str) -> str:
    """Return a signed token '<code>.<hexdigest>' for a validated invite code."""
    sig = hmac.new(config.INVITE_TOKEN_SECRET.encode(), code.encode(), hashlib.sha256).hexdigest()
    return f"{code}.{sig}"


def verify_token(token: str | None) -> bool:
    """Constant-time check that a token is well-formed and correctly signed."""
    if not token or "." not in token:
        return False
    code, _, sig = token.rpartition(".")
    expected = hmac.new(config.INVITE_TOKEN_SECRET.encode(), code.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(sig, expected)


def get_current_user_id(request: Request) -> str:
    """Resolve this request's identity: the invite code from a valid signed
    cookie, or config.DEV_USER_ID when the gate is off or the cookie is
    missing/invalid.

    Only reachable with a missing/invalid cookie for exempt paths (e.g.
    /api/health) — require_beta already 403s protected routes before this
    runs for a request without a valid cookie.
    """
    if config.BETA_GATE_ENABLED:
        token = request.cookies.get(COOKIE_NAME)
        if verify_token(token):
            code, _, _ = token.rpartition(".")
            return code
    return config.DEV_USER_ID


def validate_code(conn: sqlite3.Connection, code: str) -> bool:
    """Consume a code's first claim (gated by max_uses), or confirm an
    already-claimed code for repeat login on another device.

    An invite code is a one-time claim gate, then a permanent password for
    that identity — re-entering an already-claimed code must keep working
    (multi-device access), not fail as "exhausted" after its first use.

    Always rejects `config.DEV_USER_ID` even if a row with that exact code
    exists — that identity is reserved for local dev/test/health-check
    fallback and must never be redeemable as a real invite code.
    """
    if code == config.DEV_USER_ID:
        return False
    cur = conn.execute(
        "UPDATE invite_codes SET used = used + 1 WHERE code = ? AND used < max_uses",
        (code,),
    )
    if cur.rowcount > 0:
        return True
    row = conn.execute(
        "SELECT 1 FROM invite_codes WHERE code = ? AND used > 0", (code,)
    ).fetchone()
    return row is not None


# Paths reachable without a valid beta cookie: the health check and invite
# validate endpoint (exact match), plus any non-/api path (the SPA shell + static
# assets, so the gate screen loads).
_EXEMPT_PATHS = {"/api/health", "/api/invite/validate"}


def require_beta(request: Request) -> None:
    """FastAPI dependency: 403 if the gate is on and the beta cookie is missing/invalid.

    Exempt: the invite endpoint, health checks, and every non-/api path (so the
    frontend shell can load and show the gate screen). No-op when the gate is off.
    """
    if not config.BETA_GATE_ENABLED:
        return
    path = request.url.path
    if not path.startswith("/api/") or path in _EXEMPT_PATHS:
        return
    if not verify_token(request.cookies.get(COOKIE_NAME)):
        raise HTTPException(status_code=403, detail="Beta access required")
