# Per-User Data Isolation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give each invited beta tester their own isolated SQLite database, keyed by their invite code, so testers stop sharing one global tennis journal.

**Architecture:** Split today's single `rally.db` into a **control DB** (`invite_codes` only, unchanged location `backend/rally.db`) and one **per-user data DB** per redeemed invite code (`backend/data/users/rally_<code>.db`, the existing `schema.sql` verbatim). The invite code itself is the `user_id` — no new `users` table. A new `beta.get_current_user_id` FastAPI dependency resolves the code from the signed cookie (or falls back to a fixed `"local"` identity when the gate is off); `db.get_db` uses it to pick which file to open. `agent.py`/`consolidate.py` need no query changes — every existing query still just operates on "the" database, there's now one such database per user instead of one globally. Two small, unavoidable exceptions: `agent.py`'s `MemoryAgent` and `sessions.py`'s `EpisodicStore` gain a `user_id` constructor parameter (defaulted to the dev identity, so no test that constructs them directly needs to change), because `EpisodicStore.log_video_session`'s background thread must know which file to reconnect to.

**Tech Stack:** Python 3.12, FastAPI, sqlite3 (stdlib), pytest.

## Global Constraints

- Follow the existing docstring conventions in `.claude/CLAUDE.md`: Google-style for large functions/classes, compact one-liners for small ones, comments only where the *why* isn't obvious from the code.
- Git commits use `--author="claude <claude@noreply>"` per `.claude/CLAUDE.md`.
- Every invite code going forward is single-use (`max_uses=1`) — no code change enforces this (the existing `used < max_uses` check in `beta.validate_code` already supports it); it's an operational convention when inserting rows.
- No new third-party dependencies.
- Reference spec: `docs/superpowers/specs/2026-07-17-per-user-data-isolation-design.md`.

---

### Task 1: Split the schema and rebuild `db.py` around per-user + control databases

**Files:**
- Create: `backend/app/control_schema.sql`
- Modify: `backend/app/schema.sql`
- Modify: `backend/app/config.py`
- Modify: `backend/app/db.py`
- Modify: `backend/tests/test_db.py`

**Interfaces:**
- Produces: `config.DATA_DIR: Path`, `config.DEV_USER_ID: str` ("local"); `db.user_db_path(user_id: str) -> Path`; `db.connect(user_id: str) -> sqlite3.Connection`; `db.connect_control() -> sqlite3.Connection`; `db.init_db(user_id: str) -> None`; `db.init_control_db() -> None`; `db.get_db(user_id: str = config.DEV_USER_ID)` (generator, not yet wired as a live FastAPI dependency — Task 4 swaps the default for `Depends(beta.get_current_user_id)` once that function exists); `db.get_control_db()` (FastAPI generator dependency, no params). These are consumed by Tasks 2–4.

- [ ] **Step 1: Create `backend/app/control_schema.sql`**

```sql
-- Rally control DB (SQLite): invite codes only. Global across all users — see
-- app/schema.sql for the per-user data DB (sessions, patterns, scores, ...).
--
-- Pre-generated codes, inserted manually. No admin UI. A signed cookie
-- (see app/beta.py) carries proof-of-entry after a successful validation; the
-- code itself doubles as the per-user data DB's identity (app/db.py).

PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS invite_codes (
    code       TEXT PRIMARY KEY,               -- e.g. 'RALLY-BETA-A1B2C3D4'
    max_uses   INTEGER NOT NULL DEFAULT 1,
    used       INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
```

- [ ] **Step 2: Remove `invite_codes` from `backend/app/schema.sql`**

Delete this block from the end of the file (it now lives in `control_schema.sql`):

```sql
-- ============ Beta access control (invite codes) ============
-- Pre-generated codes, inserted manually. No admin UI. A signed cookie
-- (see app/beta.py) carries proof-of-entry after a successful validation.
CREATE TABLE IF NOT EXISTS invite_codes (
    code       TEXT PRIMARY KEY,               -- e.g. 'RALLY-BETA-A1B2C3D4'
    max_uses   INTEGER NOT NULL DEFAULT 1,
    used       INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
```

The file should now end at the `dimension_scores` seed insert (the `-- ============ Output ============` section and everything before it stays; `-- ============ Memory-loop bookkeeping (nanobot-style) ============` and its tables stay too — only the final invite-codes block is removed).

Also update the file's opening comment to note the new scope — change:

```sql
-- Rally memory schema (SQLite).
```

to:

```sql
-- Rally per-user data schema (SQLite). One file per redeemed invite code
-- (app/db.py); see app/control_schema.sql for the global invite_codes table.
```

- [ ] **Step 3: Add `DATA_DIR` and `DEV_USER_ID` to `backend/app/config.py`**

Replace this line:

```python
DB_PATH = Path(_env("RALLY_DB_PATH", str(Path(__file__).resolve().parent.parent / "rally.db")))
```

with:

```python
# Control DB: invite_codes only, global (not per-user).
DB_PATH = Path(_env("RALLY_DB_PATH", str(Path(__file__).resolve().parent.parent / "rally.db")))

# Per-user data dir: each redeemed invite code gets its own rally_<code>.db here.
DATA_DIR = Path(_env("RALLY_DATA_DIR", str(Path(__file__).resolve().parent.parent / "data" / "users")))

# Identity used when the beta gate is off (local dev, tests, scripts), and as the
# fallback for exempt paths hit without a cookie (e.g. /api/health).
DEV_USER_ID = "local"
```

- [ ] **Step 4: Write the failing tests for the new `db.py` surface**

Replace the full contents of `backend/tests/test_db.py`:

```python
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
```

- [ ] **Step 5: Run the tests to verify they fail**

Run: `cd backend && uv run pytest tests/test_db.py -v`
Expected: FAIL — `AttributeError: module 'app.db' has no attribute 'user_db_path'` (and similar) since `db.init_db`/`db.connect` don't yet take a `user_id` argument.

- [ ] **Step 6: Rewrite `backend/app/db.py`**

Replace the full file contents:

```python
"""SQLite access.

Two tiers of database: one global **control DB** (`config.DB_PATH`) holding
only `invite_codes`, and one **per-user data DB** per redeemed invite code
(`config.DATA_DIR/rally_<user_id>.db`) holding everything else — sessions,
patterns, concepts, scores, the consolidation cursor. `user_id` is the invite
code itself (see `beta.get_current_user_id`, wired into `get_db` by a later
task); there is no separate `users` table.
"""

import re
import sqlite3
from pathlib import Path

from . import config
from .models import Change

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"
CONTROL_SCHEMA_PATH = Path(__file__).resolve().parent / "control_schema.sql"

# Pre-enum name for what is now Change.FADING; only legacy rows still carry it.
_RETIRED_CHANGE_LABEL = "decayed"

_UNSAFE_USER_ID_CHARS = re.compile(r"[^A-Za-z0-9_-]")


def user_db_path(user_id: str) -> Path:
    """Path to `user_id`'s data DB. Characters outside [A-Za-z0-9_-] are
    replaced with '_' so a user_id can never point outside DATA_DIR."""
    slug = _UNSAFE_USER_ID_CHARS.sub("_", user_id)
    return config.DATA_DIR / f"rally_{slug}.db"


def connect(user_id: str) -> sqlite3.Connection:
    # check_same_thread=False: FastAPI enters the get_db dependency and runs the
    # endpoint in potentially different threadpool threads. Each connection is
    # still request-scoped and used sequentially, so this is safe.
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(user_db_path(user_id), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def connect_control() -> sqlite3.Connection:
    conn = sqlite3.connect(config.DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(user_id: str) -> None:
    """Create the schema and backfill columns added to it after first run, for
    `user_id`'s data DB.

    `CREATE TABLE IF NOT EXISTS` never alters an existing table, so a DB created
    against an older schema keeps its old shape. After (re)running the schema we
    reconcile each table against the canonical schema and ADD COLUMN any that are
    missing — an idempotent migration that keeps existing data.
    """
    conn = connect(user_id)
    try:
        schema = SCHEMA_PATH.read_text()
        conn.executescript(schema)
        _add_missing_columns(conn, schema)
        _migrate_data(conn)
        conn.commit()
    finally:
        conn.close()


def init_control_db() -> None:
    """Create the control DB (`invite_codes` only). Idempotent."""
    conn = connect_control()
    try:
        conn.executescript(CONTROL_SCHEMA_PATH.read_text())
        conn.commit()
    finally:
        conn.close()


def _add_missing_columns(conn: sqlite3.Connection, schema: str) -> None:
    # Canonical column set per table, read from a throwaway DB built from the
    # same schema — avoids brittle SQL parsing and stays correct as schema grows.
    reference = sqlite3.connect(":memory:")
    try:
        reference.executescript(schema)
        for (table,) in reference.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall():
            want = {r[1]: r for r in reference.execute(f"PRAGMA table_info({table})")}
            have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
            for name, (_cid, _name, ctype, notnull, default, _pk) in want.items():
                if name in have:
                    continue
                decl = f'"{name}" {ctype}'
                if default is not None and "(" not in str(default):
                    decl += f" DEFAULT {default}"  # constant default
                elif default is None and notnull:
                    decl += " NOT NULL DEFAULT ''"  # ADD COLUMN NOT NULL needs a default
                # A non-constant default (e.g. datetime('now')) is illegal in
                # ADD COLUMN, so such a column is added nullable without it. In
                # practice these columns (timestamps) predate any migration.
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {decl}")
    finally:
        reference.close()


def _migrate_data(conn: sqlite3.Connection) -> None:
    """Idempotent data migrations that schema-level reconciliation can't express."""
    # 2026-07-07: rename the retired 'decayed' event label to Change.FADING everywhere.
    conn.execute(
        "UPDATE patterns SET last_change=? WHERE last_change=?",
        (Change.FADING, _RETIRED_CHANGE_LABEL),
    )
    # consolidation_runs.ops_json carries diff keys; patch {decayed: N} → {fading: N}.
    for run_id, ops in conn.execute(
        "SELECT id, ops_json FROM consolidation_runs WHERE ops_json LIKE ?",
        (f"%{_RETIRED_CHANGE_LABEL}%",),
    ):
        updated = ops.replace(f'"{_RETIRED_CHANGE_LABEL}"', f'"{Change.FADING}"')
        conn.execute("UPDATE consolidation_runs SET ops_json=? WHERE id=?", (updated, run_id))
    # 2026-07-08: 'strength' renamed to 'severity'. Backfill the new column from the old
    # one ONCE on a pre-rename DB (guarded by a meta flag so later app-written severities
    # are never re-clobbered by the now-stale 'strength' column, which is left in place).
    if not conn.execute("SELECT 1 FROM meta WHERE key='severity_migrated'").fetchone():
        for table in ("patterns", "concepts"):
            cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
            if "strength" in cols and "severity" in cols:
                conn.execute(f"UPDATE {table} SET severity = strength")
        conn.execute("INSERT OR IGNORE INTO meta (key, value) VALUES ('severity_migrated', '1')")


# Per-process cache of data-DB paths whose schema has already been applied this
# run, so a normal request doesn't re-scan every table on every call. Keyed by
# resolved path (not user_id) so it can't go stale across a changed DATA_DIR
# (e.g. between test runs that each use a fresh tmp_path).
_initialized_paths: set[Path] = set()


def get_db(user_id: str = config.DEV_USER_ID):
    """Yields a connection to `user_id`'s data DB, creating and migrating its
    schema on first sight this process.

    The default here is a plain constant, not yet a live FastAPI dependency:
    `beta.get_current_user_id` (added in a later task) doesn't exist when this
    module is first written, and a `Depends(...)` default is evaluated at
    `def` time, so wiring it here would break on import. main.py's task swaps
    this default for `Depends(beta.get_current_user_id)` once that function
    exists, so the per-request cookie resolves the real user_id.
    """
    path = user_db_path(user_id)
    if path not in _initialized_paths:
        init_db(user_id)
        _initialized_paths.add(path)
    conn = connect(user_id)
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def get_control_db():
    """FastAPI dependency: yields a connection to the control DB (invite_codes)."""
    conn = connect_control()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()
```

- [ ] **Step 7: Run the tests to verify they pass**

Run: `cd backend && uv run pytest tests/test_db.py -v`
Expected: PASS (5 tests).

- [ ] **Step 8: Commit**

```bash
git add backend/app/control_schema.sql backend/app/schema.sql backend/app/config.py backend/app/db.py backend/tests/test_db.py
git commit --author="claude <claude@noreply>" -m "feat(backend): split control/per-user SQLite DBs

Each invite code will get its own rally_<code>.db; the control DB keeps
only invite_codes. db.py now takes a user_id everywhere; callers are
updated in the following commits."
```

Note: this commit alone leaves `beta.py`/`main.py`/`agent.py`/`sessions.py` and their tests broken (they still call the old no-arg `db.init_db()`/`db.connect()` and `db.get_db` no longer has the shape `main.py` expects). That's expected — Tasks 2–4 fix every caller. If your workflow requires a green test suite at every commit, squash Tasks 1–4 into one commit instead of committing after each task.

---

### Task 2: Add `beta.get_current_user_id` and repoint the control-DB tests

**Files:**
- Modify: `backend/app/beta.py`
- Modify: `backend/tests/test_beta.py`

**Interfaces:**
- Consumes: `config.BETA_GATE_ENABLED`, `config.DEV_USER_ID` (Task 1); `beta.COOKIE_NAME`, `beta.verify_token` (existing).
- Produces: `beta.get_current_user_id(request: Request) -> str` — consumed by `db.get_db` (Task 1, already wired) and `main.py`'s `get_agent` (Task 4).

- [ ] **Step 1: Write the failing tests**

Replace the full contents of `backend/tests/test_beta.py`:

```python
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


def test_validate_code_consumes_a_use(conn):
    _add_code(conn, "C", max_uses=1, used=0)
    assert beta.validate_code(conn, "C") is True
    assert beta.validate_code(conn, "C") is False   # now exhausted
    assert conn.execute("SELECT used FROM invite_codes WHERE code='C'").fetchone()["used"] == 1


def test_validate_code_unknown_is_false(conn):
    assert beta.validate_code(conn, "NOPE") is False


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
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `cd backend && uv run pytest tests/test_beta.py -v`
Expected: FAIL — `AttributeError: module 'app.beta' has no attribute 'get_current_user_id'`, plus failures from `db.init_control_db`/`db.connect_control` not yet used correctly by `main.py` (Task 4 fixes the latter — for now some `gated_client`-based tests may still fail after Step 3 until Task 4 lands; that's expected and called out again at the end of Task 4).

- [ ] **Step 3: Add `get_current_user_id` to `backend/app/beta.py`**

Add this function after `verify_token` (before `validate_code`):

```python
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
```

- [ ] **Step 4: Run the tests again**

Run: `cd backend && uv run pytest tests/test_beta.py -v`
Expected: the `get_current_user_id` unit tests (Step 1's new tests, not using `gated_client`) PASS. The `conn`-fixture tests (`test_validate_code_*`) PASS. The `gated_client`-based tests will still fail until Task 4 wires `main.py` to `db.get_control_db`/`beta.get_current_user_id` — confirm the failures are all in `gated_client`-based tests (`test_gated_endpoint_403_without_cookie` and below), not elsewhere.

- [ ] **Step 5: Commit**

```bash
git add backend/app/beta.py backend/tests/test_beta.py
git commit --author="claude <claude@noreply>" -m "feat(backend): add beta.get_current_user_id identity resolution

Resolves the invite code from the signed cookie as the per-user data
DB identity, falling back to a fixed dev identity when the gate is
off. main.py wiring (Task 4) makes the gated_client tests pass again."
```

---

### Task 3: Thread `user_id` through `MemoryAgent` and `EpisodicStore`

**Files:**
- Modify: `backend/app/agent.py`
- Modify: `backend/app/sessions.py`
- Modify: `backend/tests/test_sessions_video.py`
- Modify: `backend/tests/conftest.py` (`conn` fixture only — see note below)

**Note (added after Task 3's review):** Task 1 changed `db.init_db`/`db.connect` to require a `user_id` argument, which broke `conftest.py`'s shared `conn` fixture (it still called them with none) — but the fix for that fixture wasn't scheduled until Task 4. That made this task's own Step 6 regression check (`test_frameworks.py`, `test_concepts.py`, `test_ingest.py`, which all resolve to the shared `conn` fixture with no local override) impossible to pass without touching `conftest.py` — a genuine plan-sequencing gap, not implementer scope creep. The fix is pulled forward into this task: `conftest.py`'s `conn` fixture (only) is updated here, using the exact same change Task 4 already specifies for it. Task 4's own `conftest.py` step becomes a no-op for `conn` and still handles the `client` fixture, which this task does not touch.

**Interfaces:**
- Consumes: `config.DEV_USER_ID` (Task 1); `db.user_db_path` (Task 1).
- Produces: `MemoryAgent(conn, user_id: str = config.DEV_USER_ID)`; `EpisodicStore(conn, user_id: str = config.DEV_USER_ID)` — consumed by `main.py`'s `get_agent` (Task 4) and every test that constructs these directly (unaffected, since the default keeps them pointed at the dev-identity DB already set up by their `conn` fixture).

- [ ] **Step 1: Write the failing test**

`test_sessions_video.py`'s existing `conn` fixture monkeypatches `config.DB_PATH`, which `EpisodicStore.log_video_session`'s background thread reads today. After this task it must read `config.DATA_DIR` instead (via `db.user_db_path`). Replace the fixture at the top of `backend/tests/test_sessions_video.py`:

```python
@pytest.fixture
def conn(tmp_path, monkeypatch):
    from app import config

    monkeypatch.setattr(config, "DB_PATH", tmp_path / "t.db")
    db.init_db()
    c = db.connect()
    yield c
    c.close()
```

with:

```python
@pytest.fixture
def conn(tmp_path, monkeypatch):
    from app import config

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    db.init_db(config.DEV_USER_ID)
    c = db.connect(config.DEV_USER_ID)
    yield c
    c.close()
```

- [ ] **Step 2: Run the video session tests to verify they fail**

Run: `cd backend && uv run pytest tests/test_sessions_video.py -v`
Expected: FAIL — `db.init_db()`/`db.connect()` now require a `user_id` argument (`TypeError: init_db() missing 1 required positional argument`).

- [ ] **Step 3: Update `backend/app/agent.py`'s constructor**

Replace:

```python
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self.episodes = EpisodicStore(conn)
        self.consolidator = Consolidator(conn)
```

with:

```python
    def __init__(self, conn: sqlite3.Connection, user_id: str = config.DEV_USER_ID):
        self.conn = conn
        self.episodes = EpisodicStore(conn, user_id)
        self.consolidator = Consolidator(conn)
```

- [ ] **Step 4: Update `backend/app/sessions.py`'s constructor and background-thread path**

Replace the import line:

```python
from . import config, ingest
```

with:

```python
from . import config, db, ingest
```

Replace:

```python
class EpisodicStore:
    """Session/observation writes and journal reads over one request-scoped connection."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
```

with:

```python
class EpisodicStore:
    """Session/observation writes and journal reads over one request-scoped connection."""

    def __init__(self, conn: sqlite3.Connection, user_id: str = config.DEV_USER_ID):
        self.conn = conn
        self.user_id = user_id
```

Replace, inside `log_video_session`:

```python
        self.conn.commit()
        db_path = str(config.DB_PATH)
```

with:

```python
        self.conn.commit()
        db_path = str(db.user_db_path(self.user_id))
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `cd backend && uv run pytest tests/test_sessions_video.py -v`
Expected: PASS (all tests — `EpisodicStore(conn)` calls with no `user_id` still work via the default, and the background thread now reconnects to the same `DATA_DIR`-resolved file the fixture set up).

- [ ] **Step 6: Run the full suite's currently-passing subset to check for regressions from this task alone**

Run: `cd backend && uv run pytest tests/test_frameworks.py tests/test_concepts.py tests/test_ingest.py -v`
Expected: PASS — these construct `MemoryAgent(conn)`/`EpisodicStore(conn)` with no `user_id` and don't touch `config.DB_PATH`, so Task 1's `db.py` change is the only thing that could affect them, and the default parameter added here absorbs it.

- [ ] **Step 7: Commit**

```bash
git add backend/app/agent.py backend/app/sessions.py backend/tests/test_sessions_video.py
git commit --author="claude <claude@noreply>" -m "feat(backend): thread user_id through MemoryAgent and EpisodicStore

EpisodicStore's background video-extraction thread needs to know
which per-user DB file to reconnect to; user_id defaults to the dev
identity so every existing direct-construction test is unaffected."
```

---

### Task 4: Wire `main.py` to the per-user/control dependency chain

**Files:**
- Modify: `backend/app/db.py` (swap `get_db`'s placeholder default for the real dependency)
- Modify: `backend/app/main.py`
- Modify: `backend/tests/conftest.py`
- Modify: `backend/tests/test_consolidate.py`
- Modify: `backend/tests/test_replay.py`
- Modify: `backend/tests/test_briefing.py`
- Modify: `backend/tests/test_concepts_api.py`, `backend/tests/test_consolidate_api.py`, `backend/tests/test_sessions_api.py` (see note below — discovered during this task, not in the original file list)

**Note (added after Task 4's implementation):** Before this task, `main.py`'s `lifespan()` called the old no-arg `db.init_db()`, which raised `TypeError` on every `TestClient`-backed test's startup — masking a separate, pre-existing bug: three test files (`test_concepts_api.py`, `test_consolidate_api.py`, `test_sessions_api.py`) call `db.connect()`/`db.init_db()` directly, with no arguments, from inside test bodies (not via a fixture), to seed rows before exercising the API. Once this task fixed `lifespan()`, those tests got far enough to hit their own broken calls, and further — even after passing `config.DEV_USER_ID` — hit `sqlite3.OperationalError: no such table` because nothing had triggered lazy per-user schema creation yet (unlike fixture-based tests, these call `db.connect()` before any HTTP request goes through `get_db`). Both are fixed the same way as the rest of the plan: pass `config.DEV_USER_ID` explicitly, and call `db.init_db(config.DEV_USER_ID)` first at each such call site. This was pulled into this task (rather than escalated) because it's the same class of masked-failure gap as Task 3's `conftest.py` fix — mechanically obvious, no design judgment involved — and this task's own Step 7 ("run the full suite, expect PASS") is what surfaces it.

**Interfaces:**
- Consumes: `db.get_db`, `db.get_control_db`, `db.init_control_db`, `db.connect_control` (Task 1); `beta.get_current_user_id` (Task 2); `MemoryAgent(conn, user_id)` (Task 3).
- Produces: `db.get_db` now defaults `user_id` to `Depends(beta.get_current_user_id)` (a real, live FastAPI dependency); the full request path testable end-to-end via `TestClient`.

- [ ] **Step 1: Update the shared test fixtures**

Note: Task 3 already fixed this file's `conn` fixture (a plan-sequencing gap made that necessary there — see Task 3's note). This step's `conn` block below is therefore a no-op confirmation; the real remaining work is the `client` fixture.

Replace the full contents of `backend/tests/conftest.py`:

```python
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
```

Note (added after Task 4's review): the `client` fixture's `config.DB_PATH` override above is required, not optional — without it, `db.init_control_db()` (called from `lifespan()`) writes to the project's real `backend/rally.db` on every test run instead of an isolated tmp path. An earlier draft of this fixture dropped that line when adding `DATA_DIR`; this was caught by task review and is now corrected in the code block above.

- [ ] **Step 2: Update the three other local `conn` fixtures**

In each of `backend/tests/test_consolidate.py`, `backend/tests/test_replay.py`, `backend/tests/test_briefing.py`, replace:

```python
@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "t.db")
    db.init_db()
    c = db.connect()
    yield c
    c.close()
```

with:

```python
@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    db.init_db(config.DEV_USER_ID)
    c = db.connect(config.DEV_USER_ID)
    yield c
    c.close()
```

- [ ] **Step 3: Write the end-to-end isolation test (the actual feature proof) before fixing `main.py`**

Add to `backend/tests/test_beta.py` (after `test_validate_good_code_sets_cookie_and_unlocks`):

```python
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
```

- [ ] **Step 4: Run the currently-green suite to confirm it now fails only where expected**

Run: `cd backend && uv run pytest tests/ -v`
Expected: FAIL only in tests that go through `main.py`'s FastAPI app (anything using the `client` fixture, or `test_beta.py`'s `gated_client` — including the new `test_two_invite_codes_get_isolated_data`), since `main.py` still calls `db.init_db()` with no args in `lifespan()` and still depends on the old-shaped `db.get_db`. DB-level tests (using the `conn` fixture) should already PASS.

- [ ] **Step 5: Wire the real per-request dependency into `backend/app/db.py`'s `get_db`**

Task 1 left `get_db`'s `user_id` parameter defaulted to the plain constant `config.DEV_USER_ID`, because `beta.get_current_user_id` (added in Task 2) didn't exist when Task 1 wrote that file, and a `Depends(...)` default is evaluated at `def` time — wiring it before `get_current_user_id` existed would have broken on import. Now that Task 2 has landed it, swap the default to the real dependency.

Replace the import line in `backend/app/db.py`:

```python
from . import config
from .models import Change
```

with:

```python
from fastapi import Depends

from . import beta, config
from .models import Change
```

Replace `get_db`'s signature and docstring:

```python
def get_db(user_id: str = config.DEV_USER_ID):
    """Yields a connection to `user_id`'s data DB, creating and migrating its
    schema on first sight this process.

    The default here is a plain constant, not yet a live FastAPI dependency:
    `beta.get_current_user_id` (added in a later task) doesn't exist when this
    module is first written, and a `Depends(...)` default is evaluated at
    `def` time, so wiring it here would break on import. main.py's task swaps
    this default for `Depends(beta.get_current_user_id)` once that function
    exists, so the per-request cookie resolves the real user_id.
    """
    path = user_db_path(user_id)
```

with:

```python
def get_db(user_id: str = Depends(beta.get_current_user_id)):
    """FastAPI dependency: yields a connection to `user_id`'s data DB, creating
    and migrating its schema on first sight this process."""
    path = user_db_path(user_id)
```

Run: `cd backend && uv run pytest tests/test_db.py -v`
Expected: PASS (5 tests — none of Task 1's tests call `get_db()` directly, so this swap doesn't affect them; it only takes effect once something resolves it as a FastAPI dependency, which Step 8 below verifies).

- [ ] **Step 6: Update `backend/app/main.py`**

Replace the `lifespan` function:

```python
@asynccontextmanager
async def lifespan(app: FastAPI):
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
        handlers=[logging.StreamHandler()],
        force=True,  # override any uvicorn-configured handlers
    )
    db.init_db()
    yield
```

with:

```python
@asynccontextmanager
async def lifespan(app: FastAPI):
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
        handlers=[logging.StreamHandler()],
        force=True,  # override any uvicorn-configured handlers
    )
    db.init_control_db()  # per-user data DBs are created lazily by db.get_db
    yield
```

Replace `get_agent`:

```python
def get_agent(conn: sqlite3.Connection = Depends(db.get_db)) -> MemoryAgent:
    """Request-scoped MemoryAgent bound to the per-request connection."""
    return MemoryAgent(conn)
```

with:

```python
def get_agent(
    conn: sqlite3.Connection = Depends(db.get_db),
    user_id: str = Depends(beta.get_current_user_id),
) -> MemoryAgent:
    """Request-scoped MemoryAgent bound to the per-request, per-user connection."""
    return MemoryAgent(conn, user_id)
```

Replace `validate_invite`'s connection dependency:

```python
@app.post("/api/invite/validate")
def validate_invite(body: InviteIn, response: Response, conn: sqlite3.Connection = Depends(db.get_db)):
```

with:

```python
@app.post("/api/invite/validate")
def validate_invite(body: InviteIn, response: Response, conn: sqlite3.Connection = Depends(db.get_control_db)):
```

- [ ] **Step 7: Run the full suite to verify everything passes**

Run: `cd backend && uv run pytest tests/ -v`
Expected: PASS — all tests, including `test_beta.py`'s `gated_client`-based tests, the new `test_two_invite_codes_get_isolated_data`, and every test using `conftest.py`'s `client` fixture. If `test_two_invite_codes_get_isolated_data` alone fails while everything else passes, the bug is in Step 5's `db.py` swap or Step 6's `main.py` wiring — check that `get_db`'s `user_id` default actually reads `Depends(beta.get_current_user_id)` and that `get_agent`'s `user_id` dependency is reaching `EpisodicStore` (add a print/breakpoint in `MemoryAgent.__init__` if needed).

- [ ] **Step 8: Commit**

```bash
git add backend/app/db.py backend/app/main.py backend/tests/conftest.py backend/tests/test_consolidate.py backend/tests/test_replay.py backend/tests/test_briefing.py backend/tests/test_beta.py
git commit --author="claude <claude@noreply>" -m "feat(backend): wire per-user data DBs through main.py

get_agent and /api/invite/validate now resolve the right database —
per-user for the agent, control for invite codes. db.get_db's user_id
now resolves from the real per-request cookie via
beta.get_current_user_id. Adds an end-to-end test proving two invite
codes see fully isolated session data."
```

---

### Task 5: Update dev scripts to pass an explicit user_id

**Files:**
- Modify: `backend/scripts/seed_inspect.py`
- Modify: `backend/scripts/polish.py`

**Interfaces:**
- Consumes: `config.DEV_USER_ID`, `db.init_db(user_id)`, `db.connect(user_id)`, `MemoryAgent(conn, user_id)` (Tasks 1 & 3).

These scripts have no existing pytest coverage (they're manual eval tooling, per `ABOUT.md`'s description of `seed_inspect.py`/`polish.py`), so this task is verified by import + a dry `--help` run rather than a new test file.

- [ ] **Step 1: Update `backend/scripts/seed_inspect.py`**

Add `from app import config` near the other `from app import ...` lines (after `from app.agent import MemoryAgent`):

```python
from app import db  # noqa: E402
from app.agent import MemoryAgent  # noqa: E402
from app import config  # noqa: E402
```

Replace the three call sites:

```python
    db.init_db()  # re-seed the six dimension_scores + meta cursors
```
→
```python
    db.init_db(config.DEV_USER_ID)  # re-seed the six dimension_scores + meta cursors
```

```python
    db.init_db()
    conn = db.connect()
    agent = MemoryAgent(conn)
```
→
```python
    db.init_db(config.DEV_USER_ID)
    conn = db.connect(config.DEV_USER_ID)
    agent = MemoryAgent(conn, config.DEV_USER_ID)
```

- [ ] **Step 2: Update `backend/scripts/polish.py`**

In `_wipe_db`, replace:

```python
    from app import db as dbm
    conn.execute("PRAGMA foreign_keys=OFF")
```

with:

```python
    from app import config, db as dbm
    conn.execute("PRAGMA foreign_keys=OFF")
```

and, later in the same function, replace:

```python
    dbm.init_db()
```

with:

```python
    dbm.init_db(config.DEV_USER_ID)
```

In `cmd_inspect`, replace:

```python
    from app import db as dbm
    from app.agent import MemoryAgent
    from app.ingest import parse_observations, extract_video
    from app import qwen, config
    from app.models import STROKES, FRAMEWORKS
    from app.consolidate import Consolidator
```

with (just reordering so `config` is available before first use — functionally identical import set):

```python
    from app import qwen, config
    from app import db as dbm
    from app.agent import MemoryAgent
    from app.ingest import parse_observations, extract_video
    from app.models import STROKES, FRAMEWORKS
    from app.consolidate import Consolidator
```

Then find the two lines (further down in `cmd_inspect`, near where `_wipe_db` is invoked and where the agent is built):

```python
    dbm.init_db()
    conn = dbm.connect()
    agent = MemoryAgent(conn)
```

Replace with:

```python
    dbm.init_db(config.DEV_USER_ID)
    conn = dbm.connect(config.DEV_USER_ID)
    agent = MemoryAgent(conn, config.DEV_USER_ID)
```

- [ ] **Step 3: Sanity-check both scripts still import and parse their CLI args cleanly**

Run: `cd backend && uv run python -c "import scripts.seed_inspect" 2>&1 | tail -5 || uv run python scripts/seed_inspect.py --help`
Expected: prints the argparse help text (proves the module imports without error — `sys.path.insert` in the script makes `app` importable, so use the `--help` form, not a bare `import scripts.seed_inspect`).

Run: `cd backend && uv run python scripts/polish.py --help`
Expected: prints the argparse help text.

- [ ] **Step 4: Run the full backend test suite once more to confirm the scripts changes didn't break anything importable from `app/`**

Run: `cd backend && uv run pytest tests/ -v`
Expected: PASS, unchanged from Task 4's Step 8 (these scripts aren't imported by any test).

- [ ] **Step 5: Commit**

```bash
git add backend/scripts/seed_inspect.py backend/scripts/polish.py
git commit --author="claude <claude@noreply>" -m "chore(scripts): pass explicit user_id to db/agent calls

seed_inspect.py and polish.py now target config.DEV_USER_ID's data DB
explicitly, matching db.py's new per-user signatures."
```

---

### Task 6: One-time production migration (manual, documented — not code)

**Files:**
- None (this is an ops runbook to run once against the live ECS instance, not a code change). If you'd rather have it recorded in the repo for future reference, append it as a new dated section at the bottom of `deploy/prep.sh`'s header comment instead of running ad hoc — but do not turn it into an idempotent script, since it must run exactly once.

This task has no automated test: it operates on the one real production database, which nothing in this repo can simulate meaningfully. Treat each step as a manual checklist item to run over SSH, in order, with a rollback point after Step 1.

- [ ] **Step 1: Back up the current production DB before touching anything**

```bash
ECS_HOST=ecs-user@<instance-ip> ECS_SSH_KEY=~/.ssh/key.pem
ssh -i "$ECS_SSH_KEY" "$ECS_HOST" 'cp /opt/rally/backend/rally.db /opt/rally/backend/rally.db.pre-migration.bak'
```

- [ ] **Step 2: Stop the service so no request writes to `rally.db` mid-migration**

```bash
ssh -i "$ECS_SSH_KEY" "$ECS_HOST" 'sudo systemctl stop rally'
```

- [ ] **Step 3: Deploy this branch's code (control/per-user split) without yet restarting the service**

Run the existing deploy flow from your laptop (builds the frontend, rsyncs backend + frontend/dist):

```bash
ECS_HOST=ecs-user@<instance-ip> ECS_SSH_KEY=~/.ssh/key.pem ./deploy/deploy.sh
```

Note: `deploy.sh` may itself restart the service — if so, stop it again after the sync completes, before proceeding, so Step 4's file move happens before any per-user DB gets auto-created at the same path.

```bash
ssh -i "$ECS_SSH_KEY" "$ECS_HOST" 'sudo systemctl stop rally'
```

- [ ] **Step 4: Move the existing data into a new owner-account file, and generate the owner's invite code**

Pick a code for yourself, e.g. `RALLY-BETA-OWNER01`. `user_db_path` appends a
short hash of the raw invite code to the filename (so two codes that sanitize
to the same slug can't collide), so don't hardcode the target filename —
compute it the same way the app does. On the server:

```bash
ssh -i "$ECS_SSH_KEY" "$ECS_HOST" bash -s <<'EOF'
set -euo pipefail
cd /opt/rally/backend
mkdir -p data/users
# Checkpoint the WAL into the main file first (TRUNCATE folds everything in
# and removes the -wal/-shm files), so only rally.db itself needs to move —
# no risk of leaving an unmerged WAL behind on a partial copy.
sqlite3 rally.db "PRAGMA wal_checkpoint(TRUNCATE);"
TARGET=$(uv run python -c "from app import db; print(db.user_db_path('RALLY-BETA-OWNER01'))")
mv rally.db "$TARGET"
EOF
```

Note: the moved file still has the pre-split schema, so it carries an unused,
orphaned `invite_codes` table left over from before the control/per-user
split. Per-user connections never query it, so it's harmless dead weight —
just don't be surprised to see it there later.

- [ ] **Step 5: Start the service — this creates a fresh control-only `rally.db` via `lifespan`'s `db.init_control_db()`**

```bash
ssh -i "$ECS_SSH_KEY" "$ECS_HOST" 'sudo systemctl start rally && sleep 2 && sudo systemctl status rally --no-pager'
```

Expected: service active, no errors in `journalctl -u rally -n 50`.

- [ ] **Step 6: Insert the owner's invite code and any other beta testers' codes into the new control DB**

```bash
ssh -i "$ECS_SSH_KEY" "$ECS_HOST" 'sqlite3 /opt/rally/backend/rally.db "INSERT INTO invite_codes (code, max_uses, used) VALUES ('"'"'RALLY-BETA-OWNER01'"'"', 1, 0);"'
```

Repeat with a fresh `max_uses=1` row per additional beta tester you're inviting for this round.

- [ ] **Step 7: Verify the owner's data survived the move**

```bash
curl -s -X POST https://<your-domain>/api/invite/validate -H 'content-type: application/json' -d '{"code":"RALLY-BETA-OWNER01"}' -c /tmp/rally-cookie.txt
curl -s -b /tmp/rally-cookie.txt https://<your-domain>/api/sessions | head -c 500
```

Expected: the response contains your existing dev/demo session history, not an empty list.

- [ ] **Step 8: Clean up the local cookie jar and confirm `rally.db.pre-migration.bak` is still present as a rollback point**

```bash
rm -f /tmp/rally-cookie.txt
ssh -i "$ECS_SSH_KEY" "$ECS_HOST" 'ls -la /opt/rally/backend/rally.db.pre-migration.bak'
```

Keep the backup for at least a few days after the beta launch before deleting it.
