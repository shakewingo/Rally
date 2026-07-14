# Beta Launch Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Prepare Rally for its first public beta — larger type, invite-code gating with a daily token budget, a floating feedback link, and a 6-step guided product tour.

**Architecture:** Three independent slices over the existing FastAPI + React/Vite app. Backend adds an invite-code table, a stdlib-HMAC signed-cookie gate (feature-flagged OFF by default so existing tests and dev are untouched), and an in-memory daily token budget enforced inside the Qwen client. Frontend adds an invite gate screen, a floating feedback button, and a dependency-free tour overlay. Section 4 (video journal styling) from the spec is ALREADY IMPLEMENTED and is out of scope here.

**Tech Stack:** Python 3.12, FastAPI, SQLite (`sqlite3` stdlib), pytest. React 19 + TypeScript, Vite, Tailwind v4. No new runtime dependencies.

## Global Constraints

- **No new backend dependencies.** Invite tokens are signed with the stdlib `hmac` + `hashlib` — do NOT add `itsdangerous` or any package. (Ref: code-elegance directive — reuse & modularize, keep the dependency surface small.)
- **The beta gate is feature-flagged.** `config.BETA_GATE_ENABLED` defaults to `False`. Every existing test and local dev run must keep passing with zero changes; the gate only activates when the env var is set. Gate tests enable it explicitly via `monkeypatch`.
- **Git identity:** commit with the repository's own git identity. Do NOT pass `--author="claude <claude@noreply>"`. (Ref: project `.claude/CLAUDE.md`.)
- **Docstring/comment style:** Google-style docstrings for large functions/classes; compact one-line docstrings for small ones. Match the majority style of the file being edited.
- **Backend tests** run from `backend/`: `python -m pytest`. The suite deselects `live` tests by default (`pyproject.toml`).
- **Frontend has no test harness** (only backend pytest exists). Frontend tasks are verified by `npm run build` (which runs `tsc -b && vite build`) from `frontend/`, plus a described manual check. Do NOT introduce vitest/jest.
- **i18n rule:** every new user-facing English string passed to `t(...)` MUST get a hand-written Chinese entry in `frontend/src/ui-zh.ts` (`UI_ZH`), keyed by the exact English text. Fixed UI chrome is never sent through the network translation path.

---

## Existing-Code Reference (read before starting)

- `backend/app/config.py` — flat module of `os.getenv`-backed constants. `_env(name, default)` raises if a required var is missing. Add new constants here.
- `backend/app/qwen.py` — `chat()` (line 48) and `vl_chat()` (line 93) are the two completion calls that return text. `completion.usage` (OpenAI SDK) carries `.total_tokens`. `mt_translate()` and `embed()` also call the API.
- `backend/app/main.py` — FastAPI app. `app = FastAPI(title="Rally", lifespan=lifespan)` at line 34. `get_db` dependency yields a request-scoped `sqlite3.Connection`. Endpoints are plain functions with `Depends`.
- `backend/app/db.py` — `connect()`, `init_db()` (applies `schema.sql`, then `_add_missing_columns` reconciles new columns idempotently). New tables added to `schema.sql` are auto-created on startup; `CREATE TABLE IF NOT EXISTS` + the reconciler handle migration.
- `backend/app/schema.sql` — canonical schema. Uses `CREATE TABLE IF NOT EXISTS`. Add the invite table here.
- `backend/tests/conftest.py` — `client` fixture (TestClient with lifespan, isolated `tmp_path` DB), `conn` fixture (schema-initialized connection).
- `frontend/src/App.tsx` — root component. Renders `<main>` with all cards. State via `useState`; data loaded through `fetch('/api/...')`.
- `frontend/src/index.css` — design tokens in `:root` (`--blue`, `--green`, `--ink`, `--line`, `--card`, `--muted`, `--faint`, etc.), typography classes (`.display .heading .body .caption .micro`), `.card`, `.chip`, `.eyebrow`. **This is where the `font-size` change and all new styles go.**
- `frontend/src/useTranslate.ts` — `useTranslate()` returns `t(text)`. In `en` returns text as-is; in `zh` looks up `UI_ZH`/cache, else schedules a network translation.
- `frontend/src/ui-zh.ts` — `UI_ZH: Record<string,string>` hand-written zh dictionary. Add new keys here.
- `frontend/src/LangContext.tsx` — `useLang()` → `{ lang, toggleLang }`.
- `frontend/src/main.tsx` — mounts `<LangProvider><App/></LangProvider>`.

---

## File Structure

**New backend files**
- `backend/app/budget.py` — `TokenBudget` class + module-level `budget` singleton (daily token counter).
- `backend/app/beta.py` — invite-code validation, HMAC token sign/verify, the `require_beta` FastAPI dependency.
- `backend/tests/test_budget.py` — unit tests for the counter.
- `backend/tests/test_beta.py` — API tests for the invite gate.

**Modified backend files**
- `backend/app/config.py` — new constants (budget, feedback, beta-gate, invite secret).
- `backend/app/qwen.py` — report token usage to the budget after each completion.
- `backend/app/main.py` — invite validate endpoint, admin usage endpoint, wire the gate.
- `backend/app/schema.sql` — `invite_codes` table.

**New frontend files**
- `frontend/src/components/FloatingFeedback.tsx` — fixed feedback link.
- `frontend/src/components/FloatingTourButton.tsx` — fixed `?` button.
- `frontend/src/components/InviteGate.tsx` — code-entry screen.
- `frontend/src/components/TourOverlay.tsx` — the guided tour.
- `frontend/src/tourSteps.tsx` — the 6 step definitions (JSX content, incl. the Step-1 diagram).

**Modified frontend files**
- `frontend/src/index.css` — `font-size: 115%` on `body`; feedback/tour/gate styles.
- `frontend/src/App.tsx` — `data-tour` attributes; mount feedback + tour + gate.
- `frontend/src/ui-zh.ts` — new zh strings.

---

## Task 1: Global Font Scaling

**Files:**
- Modify: `frontend/src/index.css:77-84` (the `body` rule)

**Interfaces:**
- Consumes: nothing.
- Produces: nothing consumed by later tasks (pure CSS).

- [ ] **Step 1: Add `font-size: 115%` to the `body` rule**

In `frontend/src/index.css`, the current `body` rule is:

```css
html, body, #root { min-height: 100%; }
body {
  background:
    radial-gradient(1200px 600px at 100% -10%, #faf6ee 0%, transparent 60%),
    var(--paper);
  color: var(--ink);
  font-family: var(--font-sans);
  -webkit-font-smoothing: antialiased;
}
```

Change it to add one line:

```css
html, body, #root { min-height: 100%; }
body {
  font-size: 115%;   /* cascade-zoom the entire rem/px-in-rem typography scale */
  background:
    radial-gradient(1200px 600px at 100% -10%, #faf6ee 0%, transparent 60%),
    var(--paper);
  color: var(--ink);
  font-family: var(--font-sans);
  -webkit-font-smoothing: antialiased;
}
```

- [ ] **Step 2: Build to verify no regression**

Run (from `frontend/`): `npm run build`
Expected: build succeeds (`tsc -b && vite build` exits 0), no TypeScript or CSS errors.

- [ ] **Step 3: Manual visual check**

Run (from `frontend/`): `npm run dev`, open the app.
Expected: all text is ~15% larger; layout does not overflow or break. The `.display/.heading/.body/.caption/.micro` classes use `px` values — note the spec's table says these scale because Tailwind treats them via rem cascade; the explicit `px` values in `index.css` do NOT scale, but the many Tailwind `text-[Npx]` utilities do. If headings look unchanged that is expected — the readability win comes from the Tailwind-driven text. This step is a sanity check that nothing is clipped, not a pixel audit.

- [ ] **Step 4: Commit**

```bash
git add frontend/src/index.css
git commit -m "feat(ui): scale global font size to 115% for beta readability"
```

---

## Task 2: Daily Token Budget Counter

Pure in-memory counter with a date-rollover reset. No DB, no persistence (the spec's "optional SQLite persistence for crash recovery" is a non-goal for beta — YAGNI; a process restart resetting the daily count is acceptable).

**Files:**
- Create: `backend/app/budget.py`
- Create: `backend/tests/test_budget.py`
- Modify: `backend/app/config.py`

**Interfaces:**
- Consumes: `config.DAILY_TOKEN_BUDGET` (int), `config.TOKEN_BUDGET_WARN_RATIO` (float).
- Produces:
  - `budget.py`: class `TokenBudget` with `consume(self, tokens: int) -> bool` (returns True if the spend fit within today's budget, False if it would exceed — and when False, does NOT add the tokens), `used(self) -> int` (today's spend, after rollover check), `remaining(self) -> int`, and `snapshot(self) -> dict` returning `{"used": int, "budget": int, "date": str}`.
  - Module-level singleton `budget = TokenBudget()`.
  - `TokenBudget` reads `config.DAILY_TOKEN_BUDGET` LIVE on each call (not cached at construction) so tests can monkeypatch the config value.

- [ ] **Step 1: Add config constants**

In `backend/app/config.py`, after the `QWEN_VL_FPS` block (around line 27), add:

```python
# --- Beta monitoring: daily token budget (redesign: beta launch §2.2) ---
DAILY_TOKEN_BUDGET = int(os.getenv("DAILY_TOKEN_BUDGET", "1000000"))   # tokens/day across all LLM calls
TOKEN_BUDGET_WARN_RATIO = float(os.getenv("TOKEN_BUDGET_WARN_RATIO", "0.8"))  # log a warning past this fraction
```

- [ ] **Step 2: Write the failing test**

Create `backend/tests/test_budget.py`:

```python
"""Daily token budget counter — in-memory, date-rollover reset."""

from app import config
from app.budget import TokenBudget


def test_consume_within_budget_returns_true(monkeypatch):
    monkeypatch.setattr(config, "DAILY_TOKEN_BUDGET", 1000)
    b = TokenBudget()
    assert b.consume(400) is True
    assert b.used() == 400
    assert b.remaining() == 600


def test_consume_over_budget_returns_false_and_does_not_add(monkeypatch):
    monkeypatch.setattr(config, "DAILY_TOKEN_BUDGET", 1000)
    b = TokenBudget()
    assert b.consume(700) is True
    assert b.consume(700) is False   # would exceed → rejected
    assert b.used() == 700           # rejected spend not counted


def test_rollover_resets_on_new_day(monkeypatch):
    monkeypatch.setattr(config, "DAILY_TOKEN_BUDGET", 1000)
    b = TokenBudget()
    b.consume(900)
    b._date = "2000-01-01"           # force a stale date to simulate rollover
    assert b.used() == 0             # rollover check zeroes the counter
    assert b.consume(900) is True


def test_snapshot_shape(monkeypatch):
    monkeypatch.setattr(config, "DAILY_TOKEN_BUDGET", 5000)
    b = TokenBudget()
    b.consume(1200)
    snap = b.snapshot()
    assert snap["used"] == 1200
    assert snap["budget"] == 5000
    assert isinstance(snap["date"], str) and len(snap["date"]) == 10
```

- [ ] **Step 3: Run test to verify it fails**

Run (from `backend/`): `python -m pytest tests/test_budget.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.budget'`.

- [ ] **Step 4: Implement `TokenBudget`**

Create `backend/app/budget.py`:

```python
"""In-memory daily token budget (beta launch §2.2).

A single process-wide counter that resets at the start of each calendar day
(server local time). Not persisted: a restart clears the day's count, which is
acceptable for a beta guardrail. `consume` is the enforcement seam — every LLM
call routes its token usage through it, and a False return means the caller
should refuse further work today.
"""

import logging
from datetime import date

from . import config

logger = logging.getLogger(__name__)


class TokenBudget:
    """Process-wide daily token counter with calendar-day rollover."""

    def __init__(self) -> None:
        self._date = date.today().isoformat()
        self._used = 0

    def _rollover(self) -> None:
        today = date.today().isoformat()
        if self._date != today:
            self._date = today
            self._used = 0

    def consume(self, tokens: int) -> bool:
        """Record `tokens` of usage; return False (without recording) if it would exceed today's budget."""
        self._rollover()
        if self._used + tokens > config.DAILY_TOKEN_BUDGET:
            return False
        self._used += tokens
        if self._used >= config.TOKEN_BUDGET_WARN_RATIO * config.DAILY_TOKEN_BUDGET:
            logger.warning(
                "Daily token budget at %d/%d (%.0f%%)",
                self._used, config.DAILY_TOKEN_BUDGET,
                100 * self._used / config.DAILY_TOKEN_BUDGET,
            )
        return True

    def used(self) -> int:
        """Today's token spend (applies a rollover check first)."""
        self._rollover()
        return self._used

    def remaining(self) -> int:
        """Tokens left in today's budget (never negative)."""
        return max(0, config.DAILY_TOKEN_BUDGET - self.used())

    def snapshot(self) -> dict:
        """Return {used, budget, date} for the admin usage endpoint."""
        return {"used": self.used(), "budget": config.DAILY_TOKEN_BUDGET, "date": self._date}


# Process-wide singleton shared by every LLM call and the admin endpoint.
budget = TokenBudget()
```

- [ ] **Step 5: Run test to verify it passes**

Run (from `backend/`): `python -m pytest tests/test_budget.py -v`
Expected: PASS (4 passed).

- [ ] **Step 6: Commit**

```bash
git add backend/app/budget.py backend/tests/test_budget.py backend/app/config.py
git commit -m "feat(beta): add in-memory daily token budget counter"
```

---

## Task 3: Enforce the Budget in the Qwen Client

Route token usage from each completion into `budget.consume()`. If the budget is already exhausted, raise a 429 so the endpoint surfaces it. The check is BEFORE spending is impossible (we only know the true token count after the call), so the policy is: record usage after each call, and if a call pushes us over, the NEXT call is refused. Refusal is signalled by raising `BudgetExceededError`, which `main.py` maps to HTTP 429.

**Files:**
- Modify: `backend/app/qwen.py`
- Modify: `backend/tests/test_budget.py` (add integration test for the guard)

**Interfaces:**
- Consumes: `budget` singleton and `TokenBudget` from Task 2.
- Produces:
  - `qwen.BudgetExceededError` (subclass of `RuntimeError`) — raised by `chat()` / `vl_chat()` when the budget is already spent at call time.
  - A private `qwen._charge(completion) -> None` helper that reads `completion.usage.total_tokens` (falling back to 0 if `usage` is absent) and calls `budget.consume(...)`.
  - A private `qwen._check_budget() -> None` that raises `BudgetExceededError` if `budget.remaining() <= 0`.

- [ ] **Step 1: Write the failing integration test**

Append to `backend/tests/test_budget.py`:

```python
import pytest

from app import qwen


def test_chat_raises_when_budget_exhausted(monkeypatch):
    # Zero remaining → chat refuses before making a call.
    monkeypatch.setattr(config, "DAILY_TOKEN_BUDGET", 100)
    monkeypatch.setattr(qwen.budget, "_date", qwen.budget._date)  # ensure no rollover
    monkeypatch.setattr(qwen.budget, "_used", 100)                # fully spent
    with pytest.raises(qwen.BudgetExceededError):
        qwen.chat("hello")
```

- [ ] **Step 2: Run test to verify it fails**

Run (from `backend/`): `python -m pytest tests/test_budget.py::test_chat_raises_when_budget_exhausted -v`
Expected: FAIL — `AttributeError: module 'app.qwen' has no attribute 'BudgetExceededError'`.

- [ ] **Step 3: Wire the budget into `qwen.py`**

In `backend/app/qwen.py`, add the import near the top (after `from . import config`):

```python
from .budget import budget
```

Add the error class and helpers just below the `_RETRYABLE` / `VL_TIMEOUT` constants (before `render_prompt`):

```python
class BudgetExceededError(RuntimeError):
    """Raised when the daily token budget is already spent at call time."""


def _check_budget() -> None:
    if budget.remaining() <= 0:
        raise BudgetExceededError("Daily token budget reached")


def _charge(completion) -> None:
    """Record a completion's token usage against the daily budget (best-effort)."""
    usage = getattr(completion, "usage", None)
    budget.consume(getattr(usage, "total_tokens", 0) or 0)
```

In `chat()` (currently lines 61-71), guard before the call and charge after:

```python
    _check_budget()
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    completion = client().chat.completions.create(
        model=model or config.QWEN_CHAT_MODEL,
        messages=messages,
        temperature=0.1,
        extra_body={"enable_thinking": thinking},
    )
    _charge(completion)
    return completion.choices[0].message.content
```

In `vl_chat()`, add `_check_budget()` as the first line of the function body (before the `for attempt` loop), and after a successful `completion = client()...create(...)` (inside the `try`, before `return`), add `_charge(completion)`:

```python
    model = model or config.QWEN_VL_MODEL
    last_exc: Exception | None = None
    _check_budget()

    for attempt in range(VL_MAX_RETRIES + 1):
        try:
            completion = client().chat.completions.create(
                model=model,
                messages=_build_vl_messages(prompt, video_url, system=system, fps=fps),
                temperature=0.1,
                timeout=VL_TIMEOUT,
            )
            _charge(completion)
            return completion.choices[0].message.content
```

(Leave `mt_translate` and `embed` unmetered — translation and embeddings are cheap and metering them risks blocking the UI translation path; the spec's budget targets the expensive chat/VL calls.)

- [ ] **Step 4: Run test to verify it passes**

Run (from `backend/`): `python -m pytest tests/test_budget.py -v`
Expected: PASS (5 passed).

- [ ] **Step 5: Run the full suite to confirm no regression**

Run (from `backend/`): `python -m pytest -q`
Expected: same pass/fail baseline as before this plan (the 3 pre-existing `test_sessions_video*` failures may remain; NO new failures). The budget default (1,000,000) is far above any test's usage, and tests mock `qwen.chat`, so `_check_budget`/`_charge` are exercised only where a real client is used.

- [ ] **Step 6: Commit**

```bash
git add backend/app/qwen.py backend/tests/test_budget.py
git commit -m "feat(beta): enforce daily token budget in qwen chat/vl calls"
```

## Task 4: Invite Code Table & Beta Gate Module

Adds the `invite_codes` table and a self-contained `beta.py` with: config, HMAC token sign/verify (stdlib only), code validation against the DB, and a `require_beta` dependency. The dependency is a NO-OP when `config.BETA_GATE_ENABLED` is False, so nothing changes until the flag is set.

**Files:**
- Modify: `backend/app/schema.sql`
- Modify: `backend/app/config.py`
- Create: `backend/app/beta.py`
- Create: `backend/tests/test_beta.py`

**Interfaces:**
- Consumes: `config.BETA_GATE_ENABLED` (bool), `config.INVITE_TOKEN_SECRET` (str), `db.get_db`.
- Produces:
  - `beta.sign_token(code: str) -> str` — returns `"<code>.<hexdigest>"` HMAC-SHA256 over `code` with the secret.
  - `beta.verify_token(token: str | None) -> bool` — constant-time check that a token is well-formed and its signature matches.
  - `beta.validate_code(conn, code: str) -> bool` — True and increments `used` if the code exists with `used < max_uses`; else False. Uses a single UPDATE…WHERE guarded on `used < max_uses` so it is atomic.
  - `beta.require_beta(request: Request) -> None` — FastAPI dependency; if the gate is enabled and the `rally_beta` cookie is missing/invalid, raises `HTTPException(403)`. No-op when disabled.
  - Cookie name constant `beta.COOKIE_NAME = "rally_beta"`.

- [ ] **Step 1: Add the invite table to `schema.sql`**

In `backend/app/schema.sql`, after the `meta` table block (near the end, after line ~149), add:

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

- [ ] **Step 2: Add config constants**

In `backend/app/config.py`, after the token-budget block from Task 2, add:

```python
# --- Beta access control (beta launch §2.1) ---
BETA_GATE_ENABLED = os.getenv("BETA_GATE_ENABLED", "").lower() in ("1", "true", "yes")
INVITE_TOKEN_SECRET = os.getenv("INVITE_TOKEN_SECRET", "dev-insecure-secret-change-me")
FEEDBACK_URL = os.getenv("FEEDBACK_URL", "")  # Tally/Forms/问卷星 link; empty hides the button
```

- [ ] **Step 3: Write the failing tests**

Create `backend/tests/test_beta.py`:

```python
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
```

- [ ] **Step 4: Run tests to verify they fail**

Run (from `backend/`): `python -m pytest tests/test_beta.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.beta'`.

- [ ] **Step 5: Implement `beta.py`**

Create `backend/app/beta.py`:

```python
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


def validate_code(conn: sqlite3.Connection, code: str) -> bool:
    """Atomically consume one use of `code`; return True on success, False if unknown/exhausted."""
    cur = conn.execute(
        "UPDATE invite_codes SET used = used + 1 WHERE code = ? AND used < max_uses",
        (code,),
    )
    return cur.rowcount > 0


def require_beta(request: Request) -> None:
    """FastAPI dependency: 403 if the gate is on and the beta cookie is missing/invalid."""
    if not config.BETA_GATE_ENABLED:
        return
    if not verify_token(request.cookies.get(COOKIE_NAME)):
        raise HTTPException(status_code=403, detail="Beta access required")
```

- [ ] **Step 6: Run tests to verify they pass**

Run (from `backend/`): `python -m pytest tests/test_beta.py -v`
Expected: PASS (4 passed).

- [ ] **Step 7: Commit**

```bash
git add backend/app/schema.sql backend/app/config.py backend/app/beta.py backend/tests/test_beta.py
git commit -m "feat(beta): add invite_codes table and beta gate module"
```

---

## Task 5: Wire the Gate & Admin Endpoints into the API

Adds the public `POST /api/invite/validate` (sets the cookie), the `GET /api/admin/usage` snapshot, maps `BudgetExceededError` → 429, and applies `require_beta` to the app so protected endpoints 403 without a valid cookie when the gate is on. `/api/health`, `/api/invite/validate`, and the static SPA remain ungated.

**Files:**
- Modify: `backend/app/main.py`
- Modify: `backend/tests/test_beta.py` (add API-level tests)

**Interfaces:**
- Consumes: `beta.sign_token`, `beta.validate_code`, `beta.require_beta`, `beta.COOKIE_NAME`, `budget` singleton, `qwen.BudgetExceededError`.
- Produces:
  - `POST /api/invite/validate` body `{"code": str}` → 200 `{"ok": true}` + `Set-Cookie: rally_beta=...` on success; 403 `{"detail": "Invalid or exhausted invite code"}` on failure.
  - `GET /api/admin/usage` → `budget.snapshot()`.
  - A global exception handler mapping `qwen.BudgetExceededError` → HTTP 429 with `{"detail": "Daily token budget reached. Please try again tomorrow."}`.

- [ ] **Step 1: Write the failing API tests**

Append to `backend/tests/test_beta.py`:

```python
from fastapi.testclient import TestClient

from app import main


@pytest.fixture
def gated_client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(config, "BETA_GATE_ENABLED", True)
    monkeypatch.setattr(config, "INVITE_TOKEN_SECRET", "s3cr3t")
    with TestClient(main.app) as c:
        c.app.state  # touch to ensure lifespan ran (db init)
        conn = db.connect()
        conn.execute("INSERT INTO invite_codes (code, max_uses, used) VALUES ('GOOD', 1, 0)")
        conn.commit()
        conn.close()
        yield c


def test_gated_endpoint_403_without_cookie(gated_client):
    assert gated_client.get("/api/patterns").status_code == 403


def test_health_is_never_gated(gated_client):
    assert gated_client.get("/api/health").status_code == 200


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

- [ ] **Step 2: Run tests to verify they fail**

Run (from `backend/`): `python -m pytest tests/test_beta.py -k "gated or validate or health_is or admin_usage" -v`
Expected: FAIL — `/api/invite/validate` returns 404 (endpoint not defined) and `/api/patterns` returns 200 (gate not applied).

- [ ] **Step 3: Add endpoints, exception handler, and the gate to `main.py`**

In `backend/app/main.py`, extend the imports:

```python
from fastapi import Depends, FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
```

and

```python
from . import beta, config, db, ingest, qwen, translate
from .budget import budget
```

Register the app-wide gate dependency and the budget exception handler right after `app = FastAPI(...)` (line 34). Applying the dependency at the app level (not per-route) gates everything under it; `require_beta` itself no-ops when the flag is off and returns early for exempt paths:

```python
app = FastAPI(title="Rally", lifespan=lifespan, dependencies=[Depends(beta.require_beta)])


@app.exception_handler(qwen.BudgetExceededError)
async def _budget_exceeded_handler(request: Request, exc: qwen.BudgetExceededError):
    return JSONResponse(
        status_code=429,
        content={"detail": "Daily token budget reached. Please try again tomorrow."},
    )
```

The app-level dependency runs for EVERY route including `/api/health` and the SPA. To keep those exempt, change `require_beta` in `beta.py` to allow-list them by path. Update `require_beta` (from Task 4) to:

```python
# Paths reachable without a valid beta cookie: health checks, the invite endpoint
# itself, and any non-/api path (the SPA shell + static assets, so the gate screen loads).
_EXEMPT_PREFIXES = ("/api/health", "/api/invite/validate")


def require_beta(request: Request) -> None:
    """FastAPI dependency: 403 if the gate is on and the beta cookie is missing/invalid.

    Exempt: the invite endpoint, health checks, and every non-/api path (so the
    frontend shell can load and show the gate screen). No-op when the gate is off.
    """
    if not config.BETA_GATE_ENABLED:
        return
    path = request.url.path
    if not path.startswith("/api/") or path.startswith(_EXEMPT_PREFIXES):
        return
    if not verify_token(request.cookies.get(COOKIE_NAME)):
        raise HTTPException(status_code=403, detail="Beta access required")
```

Add the endpoints. Place the invite endpoint near the top of the API routes (after `health_mt`, before `hello_qwen`):

```python
class InviteIn(BaseModel):
    code: str


@app.post("/api/invite/validate")
def validate_invite(body: InviteIn, response: Response, conn: sqlite3.Connection = Depends(db.get_db)):
    """Validate an invite code; on success set a signed beta cookie."""
    if not beta.validate_code(conn, body.code.strip()):
        raise HTTPException(status_code=403, detail="Invalid or exhausted invite code")
    response.set_cookie(
        key=beta.COOKIE_NAME,
        value=beta.sign_token(body.code.strip()),
        httponly=True,
        samesite="lax",
        max_age=60 * 60 * 24 * 30,  # 30 days
    )
    return {"ok": True}


@app.get("/api/admin/usage")
def admin_usage():
    """Beta monitoring: today's token spend against the daily budget."""
    return budget.snapshot()
```

- [ ] **Step 4: Run tests to verify they pass**

Run (from `backend/`): `python -m pytest tests/test_beta.py -v`
Expected: PASS (9 passed).

- [ ] **Step 5: Confirm the gate is inert by default (no regression)**

Run (from `backend/`): `python -m pytest -q`
Expected: baseline unchanged — the existing `client` fixture never sets `BETA_GATE_ENABLED`, so `require_beta` short-circuits and all previously-passing tests still pass. Only the 3 pre-existing `test_sessions_video*` failures (if still present) remain; NO new failures.

- [ ] **Step 6: Commit**

```bash
git add backend/app/main.py backend/app/beta.py backend/tests/test_beta.py
git commit -m "feat(beta): invite validation, admin usage, 429 budget handler, app gate"
```

- [ ] **Step 7: Document code generation in the plan's runbook**

No code change. Record for the operator (they run this manually to seed codes):

```bash
# Generate one code:
python -c "import secrets; print('RALLY-BETA-' + secrets.token_hex(4).upper())"
# Insert into the live DB (repeat / script for 50–100):
sqlite3 backend/rally.db "INSERT INTO invite_codes (code, max_uses) VALUES ('RALLY-BETA-XXXX', 1);"
```

Verify one round-trip against a running server with the gate on:
`curl -i -X POST localhost:8000/api/invite/validate -H 'Content-Type: application/json' -d '{"code":"RALLY-BETA-XXXX"}'`
Expected: `HTTP/1.1 200 OK` + a `set-cookie: rally_beta=...` header.

---

## Task 6: Floating Feedback Button (frontend)

A fixed-position link in the bottom-right, shown only when a feedback URL is configured. The URL is baked at build time via a Vite env var (`VITE_FEEDBACK_URL`) so no API call is needed.

**Files:**
- Create: `frontend/src/components/FloatingFeedback.tsx`
- Modify: `frontend/src/App.tsx`
- Modify: `frontend/src/index.css`
- Modify: `frontend/src/ui-zh.ts`

**Interfaces:**
- Consumes: `import.meta.env.VITE_FEEDBACK_URL` (string | undefined), `useTranslate`.
- Produces: default-exported `FloatingFeedback` component (no props). Renders nothing if the URL is unset.

- [ ] **Step 1: Create the component**

Create `frontend/src/components/FloatingFeedback.tsx`:

```tsx
import { useTranslate } from '../useTranslate'

// Bottom-right feedback link. Hidden unless VITE_FEEDBACK_URL is set at build time.
export default function FloatingFeedback() {
  const t = useTranslate()
  const url = import.meta.env.VITE_FEEDBACK_URL as string | undefined
  if (!url) return null
  return (
    <a
      href={url}
      target="_blank"
      rel="noopener noreferrer"
      className="floating-btn chip"
      style={{ bottom: '1.5rem', right: '1.5rem', background: 'var(--card)', border: '1px solid var(--line)', color: 'var(--ink)' }}
    >
      💬 {t('Feedback')}
    </a>
  )
}
```

- [ ] **Step 2: Add the shared floating-button style**

In `frontend/src/index.css`, at the end of the file, add:

```css
/* ── Floating action buttons (feedback / tour) ─────────────────────── */
.floating-btn {
  position: fixed;
  z-index: 50;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 8px 14px;
  border-radius: 9999px;
  box-shadow: 0 4px 14px -4px rgba(60, 50, 35, 0.25);
  cursor: pointer;
  text-decoration: none;
}
```

- [ ] **Step 3: Add the zh string**

In `frontend/src/ui-zh.ts`, add to the `UI_ZH` object (any logical spot):

```ts
  Feedback: '反馈',
```

- [ ] **Step 4: Mount it in App.tsx**

In `frontend/src/App.tsx`, add the import at the top with the other component imports:

```tsx
import FloatingFeedback from './components/FloatingFeedback'
```

Then render it just before the closing `</main>` tag (after the `pendingDelete` modal block, line ~571):

```tsx
      <FloatingFeedback />
    </main>
```

- [ ] **Step 5: Build**

Run (from `frontend/`): `npm run build`
Expected: exits 0, no type errors.

- [ ] **Step 6: Manual check**

Run (from `frontend/`): `VITE_FEEDBACK_URL=https://example.com npm run dev`, open the app.
Expected: a rounded "💬 Feedback" pill fixed at bottom-right; clicking opens the URL in a new tab. Without the env var, the button is absent.

- [ ] **Step 7: Commit**

```bash
git add frontend/src/components/FloatingFeedback.tsx frontend/src/App.tsx frontend/src/index.css frontend/src/ui-zh.ts
git commit -m "feat(beta): floating feedback button (shown when VITE_FEEDBACK_URL set)"
```

---

## Task 7: Invite Gate Screen (frontend)

A full-screen code-entry shown before the app when the backend reports the gate is on. Detection: on mount, App calls any protected endpoint; a 403 flips it into "locked" state and renders `InviteGate`. After a successful validation the cookie is set by the server and the app reloads its data.

**Files:**
- Create: `frontend/src/components/InviteGate.tsx`
- Modify: `frontend/src/App.tsx`
- Modify: `frontend/src/index.css`
- Modify: `frontend/src/ui-zh.ts`

**Interfaces:**
- Consumes: `useTranslate`.
- Produces: default-exported `InviteGate` with props `{ onUnlock: () => void }`. It POSTs `/api/invite/validate`; on 200 it calls `onUnlock()`, on 403 it shows an inline error.

- [ ] **Step 1: Create the component**

Create `frontend/src/components/InviteGate.tsx`:

```tsx
import { useState } from 'react'
import { useTranslate } from '../useTranslate'

// Full-screen invite-code entry. Shown when a protected endpoint returns 403.
export default function InviteGate({ onUnlock }: { onUnlock: () => void }) {
  const t = useTranslate()
  const [code, setCode] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function submit() {
    setBusy(true)
    setError(null)
    try {
      const r = await fetch('/api/invite/validate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ code: code.trim() }),
      })
      if (r.ok) {
        onUnlock()
      } else {
        setError(t('That code is not valid or has been used up.'))
      }
    } catch {
      setError(t('Something went wrong. Please try again.'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="invite-gate">
      <div className="card p-8 w-full max-w-sm">
        <h1 className="display">Rally</h1>
        <p className="caption mt-2">{t('Rally is in private beta. Enter your invite code to continue.')}</p>
        <input
          value={code}
          onChange={(e) => setCode(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter' && code.trim()) submit() }}
          placeholder="RALLY-BETA-XXXXXXXX"
          className="body w-full rounded-lg px-3 py-2 mt-4"
          style={{ border: '1px solid var(--line)', background: '#fffdf8' }}
        />
        <button
          onClick={submit}
          disabled={!code.trim() || busy}
          className="mt-3 w-full rounded-lg px-4 py-2.5 text-[13px] font-semibold text-white disabled:opacity-40"
          style={{ background: 'var(--ink)' }}
        >
          {busy ? t('Checking…') : t('Enter')}
        </button>
        {error && <p className="chip mt-3" style={{ color: 'var(--clay)', fontWeight: 500 }}>{error}</p>}
      </div>
    </div>
  )
}
```

- [ ] **Step 2: Add the gate style**

In `frontend/src/index.css`, at the end of the file, add:

```css
/* ── Invite gate (beta) ────────────────────────────────────────────── */
.invite-gate {
  position: fixed;
  inset: 0;
  z-index: 100;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 1rem;
  background:
    radial-gradient(1200px 600px at 100% -10%, #faf6ee 0%, transparent 60%),
    var(--paper);
}
```

- [ ] **Step 3: Add the zh strings**

In `frontend/src/ui-zh.ts`, add:

```ts
  'Rally is in private beta. Enter your invite code to continue.': 'Rally 目前处于内测阶段。请输入邀请码以继续。',
  'That code is not valid or has been used up.': '邀请码无效或已被使用。',
  'Something went wrong. Please try again.': '出了点问题，请重试。',
  Checking: '验证中…',
  'Checking…': '验证中…',
  Enter: '进入',
```

- [ ] **Step 4: Wire lock detection into App.tsx**

In `frontend/src/App.tsx`, add the import:

```tsx
import InviteGate from './components/InviteGate'
```

Add a `locked` state alongside the other `useState` hooks (near line 103):

```tsx
  const [locked, setLocked] = useState(false)
```

Change the initial data-load effect (lines 133-140) to detect a 403 on the first protected fetch. Replace it with:

```tsx
  useEffect(() => {
    // Probe a protected endpoint; a 403 means the beta gate is on and we're not unlocked.
    fetch('/api/scores').then((r) => {
      if (r.status === 403) {
        setLocked(true)
        return
      }
      loadScores()
      loadFocus()
      loadFrameworks()
      loadPatterns()
      loadSessions()
      loadBriefing()
    }).catch(() => {})
  }, [])
```

Add a `loadAll` helper next to the other `load*` fns (line ~131) so the unlock handler can reuse it:

```tsx
  const loadAll = () => {
    loadScores(); loadFocus(); loadFrameworks(); loadPatterns(); loadSessions(); loadBriefing()
  }
```

At the very start of the returned JSX (before `<main ...>`, line 310), short-circuit to the gate when locked:

```tsx
  if (locked) return <InviteGate onUnlock={() => { setLocked(false); loadAll() }} />

  return (
    <main className="min-h-screen px-5 py-10">
```

- [ ] **Step 5: Build**

Run (from `frontend/`): `npm run build`
Expected: exits 0, no type errors.

- [ ] **Step 6: Manual check (gate on)**

Start the backend with the gate on: from `backend/`, `BETA_GATE_ENABLED=1 INVITE_TOKEN_SECRET=test uvicorn app.main:app --reload`. Seed a code:
`sqlite3 backend/rally.db "INSERT INTO invite_codes (code, max_uses) VALUES ('RALLY-BETA-DEMO', 5);"`
Open the app.
Expected: the invite screen appears (app hidden). Entering `RALLY-BETA-DEMO` → the app loads. Reloading the page keeps you in (cookie persists). An unknown code → inline error.

- [ ] **Step 7: Commit**

```bash
git add frontend/src/components/InviteGate.tsx frontend/src/App.tsx frontend/src/index.css frontend/src/ui-zh.ts
git commit -m "feat(beta): invite gate screen with 403 detection and unlock"
```

---

## Task 8: Tour Step Definitions & `data-tour` Anchors

Defines the 6 tour steps (targets, titles, bilingual JSX content incl. the Step-1 memory diagram) and tags the target DOM elements. Content is bilingual inline — each step selects zh/en text from `lang` — so fixed tour chrome never routes through the network translation path.

**Files:**
- Create: `frontend/src/tourSteps.tsx`
- Modify: `frontend/src/App.tsx` (add `data-tour` attributes)

**Interfaces:**
- Consumes: `Lang` type from `./types`.
- Produces:
  - `interface TourStep { target: string | null; title: string; content: ReactNode; placement: 'top' | 'bottom' | 'left' | 'right' | 'center' }` — `target` is a CSS selector (`[data-tour="..."]`) or `null` for a centered, unanchored step.
  - `getTourSteps(lang: Lang): TourStep[]` — returns the 6 steps.
  - `data-tour` values in use: `log`, `journal`, `scout-report`, `dashboard`, `briefing`.

- [ ] **Step 1: Create the step definitions**

Create `frontend/src/tourSteps.tsx`:

```tsx
import type { ReactNode } from 'react'
import type { Lang } from './types'

export interface TourStep {
  target: string | null   // CSS selector for the highlighted element, or null for a centered step
  title: string
  content: ReactNode
  placement: 'top' | 'bottom' | 'left' | 'right' | 'center'
}

// The 3-tier memory diagram for Step 1 — CSS/flex nodes, no external dependency.
function MemoryDiagram() {
  const node = (label: string, bg: string, key: string) => (
    <span key={key} className="chip" style={{ background: bg, color: '#fff', padding: '3px 8px', borderRadius: 6 }}>
      {label}
    </span>
  )
  const row = (children: ReactNode) => (
    <div style={{ display: 'flex', gap: 6, justifyContent: 'center', flexWrap: 'wrap' }}>{children}</div>
  )
  const arrow = <div style={{ textAlign: 'center', color: 'var(--faint)', fontSize: 14, lineHeight: 1 }}>↓</div>
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 6, marginTop: 10 }}>
      {row([node('Observation', 'var(--blue)', 'o1'), node('Observation', 'var(--blue)', 'o2'), node('Observation', 'var(--blue)', 'o3')])}
      {arrow}
      {row([node('Pattern', 'var(--amber)', 'p1'), node('Pattern', 'var(--amber)', 'p2')])}
      {arrow}
      {row([node('Concept', 'var(--green)', 'c1')])}
      {arrow}
      {row([node('Briefing', 'var(--ink)', 'b1')])}
    </div>
  )
}

export function getTourSteps(lang: Lang): TourStep[] {
  const zh = lang === 'zh'
  return [
    {
      target: null,
      placement: 'center',
      title: zh ? 'Rally 的三层记忆系统' : "Rally's 3-Tier Memory",
      content: (
        <>
          <p>
            {zh
              ? 'Rally 从你的日志中提取观察 (Observations)，发现重复模式 (Patterns)，归为概念 (Concepts)，最终生成一份简报 (Briefing)。每一层向上抽象，从具体到概括。'
              : 'Rally extracts Observations from your logs, finds repeating Patterns, groups them into Concepts, and finally writes a Briefing. Each tier abstracts upward — from the specific to the general.'}
          </p>
          <MemoryDiagram />
        </>
      ),
    },
    {
      target: '[data-tour="log"]',
      placement: 'bottom',
      title: zh ? '记录训练' : 'Log a Session',
      content: (
        <p>
          {zh
            ? '在这里记录你的任何想法、经历、反思。Rally 会从你的文字中提取关键信息，更新你的记忆系统。'
            : 'Jot down any thought, experience, or reflection here. Rally pulls the key signals from your words and updates your memory.'}
        </p>
      ),
    },
    {
      target: '[data-tour="journal"]',
      placement: 'left',
      title: zh ? '日志 (Journal)' : 'Journal',
      content: (
        <p>
          {zh
            ? '每记录一条 Session，Rally 的记忆系统就会提取 Observation（观察点）——你日志中具体的事实、想法和行动。点击任意 session 查看它的 observations。'
            : 'Every session you log feeds the memory system, which extracts Observations — the concrete facts, thoughts, and actions in your log. Click any session to see its observations.'}
        </p>
      ),
    },
    {
      target: '[data-tour="scout-report"]',
      placement: 'right',
      title: zh ? '侦察报告 (Scouting Report)' : 'Scouting Report',
      content: (
        <ul style={{ listStyle: 'disc', paddingLeft: 18, display: 'flex', flexDirection: 'column', gap: 4 }}>
          <li>{zh ? 'Pattern：多个 observation 指向同一主题时，Rally 生成一个 pattern。' : 'Pattern: when several observations point at one theme, Rally forms a pattern.'}</li>
          <li>{zh ? '状态：active（活跃）、resolving（消退中）、resolved（已解决）。' : 'Status: active, resolving, resolved. New finds are active; they fade when they stop appearing.'}</li>
          <li>{zh ? 'Score：综合出现频率、最近性与重要性，越高越显著。' : 'Score: blends frequency, recency, and severity — higher means more prominent.'}</li>
          <li>{zh ? 'Seen X times：这个 pattern 在日志中出现了多少次。' : 'Seen X times: how often this pattern showed up in your logs.'}</li>
        </ul>
      ),
    },
    {
      target: '[data-tour="dashboard"]',
      placement: 'bottom',
      title: zh ? '仪表盘 (Dashboard)' : 'Dashboard',
      content: (
        <p>
          {zh
            ? '左侧「击球评分」是六个维度的分数，用 EWMA（指数加权移动平均）计算，越近的日志权重越高。右侧「框架健康度」展示每个 concept 框架的状态，分数由框架下的 patterns 综合得出。'
            : 'On the left, Stroke Scores rate six dimensions via EWMA (recent logs weigh more). On the right, Framework Health shows each concept framework’s state, scored from the patterns beneath it.'}
        </p>
      ),
    },
    {
      target: '[data-tour="briefing"]',
      placement: 'bottom',
      title: zh ? '简报 (Briefing)' : 'Briefing',
      content: (
        <p>
          {zh
            ? 'Briefing 是记忆系统的最终输出。它综合当前最活跃的 patterns、维度分数和关注点，用自然语言总结你的状态。可随时刷新生成新的 briefing。'
            : 'The Briefing is the memory system’s final output — a natural-language summary of your most active patterns, scores, and focus. Refresh it any time.'}
        </p>
      ),
    },
  ]
}
```

- [ ] **Step 2: Add `data-tour` attributes in App.tsx**

In `frontend/src/App.tsx`, tag the five targets.

Wrap the Dashboard (line 335):

```tsx
        {scores && (
          <div data-tour="dashboard">
            <Dashboard scores={scores} focus={focus} frameworks={frameworks} />
          </div>
        )}
```

Tag both briefing branches (lines 344-347) — wrap the card branch, add the attribute to the empty-state section:

```tsx
        {briefing ? (
          <div data-tour="briefing">
            <BriefingCard briefing={briefing} onRefresh={genBriefing} busy={briefingBusy} />
          </div>
        ) : (
          <section className="card p-6 rise" data-tour="briefing" style={{ animationDelay: '180ms' }}>
```

Tag the "Log a Session" section (line 365):

```tsx
        <section className="card p-6 rise" data-tour="log" style={{ animationDelay: '260ms' }}>
```

Wrap the two-column row's children (lines 524-527), keeping equal-height with `h-full`:

```tsx
        <section className="grid gap-4 lg:grid-cols-2 lg:h-[600px]">
          <div data-tour="scout-report" className="h-full"><ScoutReport patterns={patterns} /></div>
          <div data-tour="journal" className="h-full">
            <Journal sessions={sessions} onDelete={setPendingDelete} onRetry={retrySession} deleting={deleting} retrying={retrying} />
          </div>
        </section>
```

- [ ] **Step 3: Build**

Run (from `frontend/`): `npm run build`
Expected: exits 0, no type errors.

- [ ] **Step 4: Commit**

```bash
git add frontend/src/tourSteps.tsx frontend/src/App.tsx
git commit -m "feat(tour): tour step definitions and data-tour anchors"
```

---

## Task 9: Tour Overlay & Launch Button

The overlay renders a dimmed backdrop, highlights the current target via its `getBoundingClientRect()`, and shows a tooltip card with progress + Back/Next/Close. A floating `?` button (above the feedback button) starts it. Completion is stored in `localStorage` so it does not auto-reappear; the `?` replays it any time.

**Files:**
- Create: `frontend/src/components/TourOverlay.tsx`
- Create: `frontend/src/components/FloatingTourButton.tsx`
- Modify: `frontend/src/App.tsx`
- Modify: `frontend/src/index.css`
- Modify: `frontend/src/ui-zh.ts`

**Interfaces:**
- Consumes: `getTourSteps` from `../tourSteps`; `useLang`, `useTranslate`.
- Produces:
  - `TourOverlay` (default export) props `{ onClose: () => void }` — calls `onClose` when finished or dismissed.
  - `FloatingTourButton` (default export) props `{ onClick: () => void }`.
  - localStorage key `rally-tour-done` (`"1"` once completed).

- [ ] **Step 1: Create the FloatingTourButton**

Create `frontend/src/components/FloatingTourButton.tsx`:

```tsx
// Bottom-right '?' button that launches the product tour. Sits above the feedback pill.
export default function FloatingTourButton({ onClick }: { onClick: () => void }) {
  return (
    <button
      onClick={onClick}
      aria-label="Start product tour"
      className="floating-btn"
      style={{ bottom: '5rem', right: '1.5rem', width: 40, height: 40, justifyContent: 'center', padding: 0, background: 'var(--blue)', color: '#fff', fontWeight: 700, border: 'none' }}
    >
      ?
    </button>
  )
}
```

- [ ] **Step 2: Create the TourOverlay**

Create `frontend/src/components/TourOverlay.tsx`:

```tsx
import { useEffect, useLayoutEffect, useState } from 'react'
import type { CSSProperties } from 'react'
import { useLang } from '../LangContext'
import { useTranslate } from '../useTranslate'
import { getTourSteps } from '../tourSteps'

type Rect = { top: number; left: number; width: number; height: number }

// Guided product tour. Highlights each step's target element and shows a tooltip
// card with progress + navigation. Closing or finishing calls onClose.
export default function TourOverlay({ onClose }: { onClose: () => void }) {
  const { lang } = useLang()
  const t = useTranslate()
  const steps = getTourSteps(lang)
  const [i, setI] = useState(0)
  const [rect, setRect] = useState<Rect | null>(null)

  const step = steps[i]

  function finish() {
    try { localStorage.setItem('rally-tour-done', '1') } catch { /* ignore */ }
    onClose()
  }

  // Measure the target after each step change (and on resize/scroll).
  useLayoutEffect(() => {
    function measure() {
      if (!step.target) { setRect(null); return }
      const el = document.querySelector(step.target)
      if (!el) { setRect(null); return }
      const r = el.getBoundingClientRect()
      setRect({ top: r.top, left: r.left, width: r.width, height: r.height })
      el.scrollIntoView({ behavior: 'smooth', block: 'center' })
    }
    measure()
    window.addEventListener('resize', measure)
    window.addEventListener('scroll', measure, true)
    return () => {
      window.removeEventListener('resize', measure)
      window.removeEventListener('scroll', measure, true)
    }
  }, [i, step.target])

  // Esc closes; arrow keys navigate.
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === 'Escape') finish()
      if (e.key === 'ArrowRight' && i < steps.length - 1) setI(i + 1)
      if (e.key === 'ArrowLeft' && i > 0) setI(i - 1)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  })

  // Tooltip position: centered when unanchored, else below (or above) the target.
  const pad = 8
  const tooltipStyle: CSSProperties = rect
    ? {
        position: 'fixed',
        top: step.placement === 'top' ? undefined : rect.top + rect.height + pad,
        bottom: step.placement === 'top' ? window.innerHeight - rect.top + pad : undefined,
        left: Math.max(12, Math.min(rect.left, window.innerWidth - 360)),
        width: 340,
      }
    : { position: 'fixed', top: '50%', left: '50%', transform: 'translate(-50%, -50%)', width: 360 }

  return (
    <div className="tour-backdrop" onClick={finish}>
      {rect && (
        <div
          className="tour-highlight"
          style={{ top: rect.top - 4, left: rect.left - 4, width: rect.width + 8, height: rect.height + 8 }}
        />
      )}
      <div className="tour-card card p-5" style={tooltipStyle} onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between">
          <span className="eyebrow">{i + 1} / {steps.length}</span>
          <button onClick={finish} aria-label="Close tour" className="chip" style={{ color: 'var(--faint)', fontSize: 14 }}>✕</button>
        </div>
        <h2 className="heading mt-1">{step.title}</h2>
        <div className="body mt-2">{step.content}</div>
        <div className="flex items-center justify-between mt-4">
          <button
            onClick={() => setI(i - 1)}
            disabled={i === 0}
            className="chip disabled:opacity-30"
            style={{ color: 'var(--muted)', fontWeight: 600 }}
          >
            ← {t('Back')}
          </button>
          {i < steps.length - 1 ? (
            <button
              onClick={() => setI(i + 1)}
              className="rounded-lg px-4 py-2 text-[13px] font-semibold text-white"
              style={{ background: 'var(--ink)' }}
            >
              {t('Next')} →
            </button>
          ) : (
            <button
              onClick={finish}
              className="rounded-lg px-4 py-2 text-[13px] font-semibold text-white"
              style={{ background: 'var(--green)' }}
            >
              {t('Done')}
            </button>
          )}
        </div>
      </div>
    </div>
  )
}
```

- [ ] **Step 3: Add tour styles**

In `frontend/src/index.css`, at the end of the file, add:

```css
/* ── Product tour ──────────────────────────────────────────────────── */
.tour-backdrop {
  position: fixed;
  inset: 0;
  z-index: 90;
  background: rgba(20, 16, 10, 0.45);
}
.tour-highlight {
  position: fixed;
  z-index: 91;
  border-radius: 12px;
  box-shadow: 0 0 0 3px var(--blue), 0 0 0 9999px rgba(20, 16, 10, 0.45);
  pointer-events: none;
  transition: all 0.25s cubic-bezier(0.2, 0.7, 0.2, 1);
}
.tour-card {
  z-index: 92;
  box-shadow: 0 16px 48px rgba(0, 0, 0, 0.2);
}
```

Note: `.tour-highlight`'s huge spread shadow paints the dimming around the target (cutout effect); the `.tour-backdrop` background covers the centered (no-target) step.

- [ ] **Step 4: Add zh strings**

In `frontend/src/ui-zh.ts`, add to `UI_ZH`:

```ts
  Back: '上一步',
  Next: '下一步',
  Done: '完成',
```

- [ ] **Step 5: Wire the tour into App.tsx**

In `frontend/src/App.tsx`, add imports:

```tsx
import TourOverlay from './components/TourOverlay'
import FloatingTourButton from './components/FloatingTourButton'
```

Add state near the other hooks (line ~103):

```tsx
  const [tourOpen, setTourOpen] = useState(false)
```

Render the button and overlay just before the closing `</main>`, next to `<FloatingFeedback />` from Task 6:

```tsx
      <FloatingFeedback />
      <FloatingTourButton onClick={() => setTourOpen(true)} />
      {tourOpen && <TourOverlay onClose={() => setTourOpen(false)} />}
    </main>
```

- [ ] **Step 6: Build**

Run (from `frontend/`): `npm run build`
Expected: exits 0, no type errors.

- [ ] **Step 7: Manual check**

Run (from `frontend/`): `npm run dev`, open the app.
Expected:
- A blue `?` button sits at bottom-right, above the feedback pill.
- Clicking `?` opens the tour at step 1/6 (centered, memory diagram visible).
- Next/Back move through steps; steps 2–6 highlight the log card, journal, scout report, dashboard, and briefing respectively, each scrolled into view with a glowing border.
- Progress reads "N / 6". `✕`, backdrop click, and Esc all close. Arrow keys navigate.
- Toggling EN/中 before opening changes the tour language.

- [ ] **Step 8: Commit**

```bash
git add frontend/src/components/TourOverlay.tsx frontend/src/components/FloatingTourButton.tsx frontend/src/App.tsx frontend/src/index.css frontend/src/ui-zh.ts
git commit -m "feat(tour): 6-step guided product tour overlay and launch button"
```

---

## Rollout Order (spec §6)

1. Task 1 (font) — independent, first.
2. Tasks 2–3 (token budget) — backend, independent.
3. Tasks 4–5 (invite gate) — backend.
4. Task 6 (feedback) — trivial frontend.
5. Task 7 (invite gate screen) — frontend, pairs with tasks 4–5.
6. Tasks 8–9 (tour) — largest, depends on stable UI layout (last).

## Non-Goals (spec §5)

- No user auth beyond invite codes. No per-user budget (global only). No admin UI for codes (manual DB insert). No analytics dashboard (use the DashScope console). The tour never auto-plays — the user clicks `?`. No SQLite persistence of the token budget (a restart resets the day's count — acceptable for a beta guardrail).
