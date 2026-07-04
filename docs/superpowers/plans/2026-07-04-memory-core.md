# Memory Core (Day 2) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn the append-only episodic store into an evolving semantic memory (patterns) + derived scores via a cursor-based consolidation loop the LLM proposes and code applies.

**Architecture:** Two new backend modules mirroring the Day-1 split — `app/memory.py` holds all strength/EWMA math (pure code, zero LLM, real-SQLite-testable); `app/consolidate.py` is the LLM boundary + `run_consolidation` orchestrator (cursor-based, failure-safe). Three endpoints (`POST /api/consolidate`, `GET /api/patterns`, `GET /api/scores`), a minimal journal diff banner, and a curated seed-replay mode. No schema change — all tables exist from Day 0.

**Tech Stack:** Python 3.12 · FastAPI · SQLite (stdlib `sqlite3`) · OpenAI SDK → DashScope (Qwen) · pytest · React 19 + Vite + Tailwind.

**Spec:** `docs/superpowers/specs/2026-07-04-memory-core-design.md`

**Conventions (carry over from Day 1):**
- TDD: write the failing test first; mock ONLY at the `qwen.chat` seam — never the DB or our own code.
- Google-style docstrings for substantial functions; compact for small ones.
- Git: use the repo's normal identity (no `--author` override). Commit after each green task.
- Run fast tests: `cd backend && uv run pytest`. Live tests: `uv run pytest -m live -o addopts=""`.

---

### Task 1: Consolidation config constants

**Files:**
- Modify: `backend/app/config.py` (append a constants block)

- [ ] **Step 1: Add the tunable constants block**

Append to `backend/app/config.py` (after the `FRONTEND_DIST` line):

```python

# --- Consolidation / decay (PLAN.md §4.1) — one tunable block ---
DECAY_FACTOR = 0.85         # active, unreinforced patterns per run
STRENGTHEN_BOOST = 0.3      # strength += BOOST × (1 − strength)
FADE_FLOOR = 0.25           # strength below this → status 'faded'
NEW_PATTERN_STRENGTH = 0.5  # a fresh pattern's starting strength
EWMA_ALPHA = 0.35           # score ← ALPHA × rating + (1 − ALPHA) × score
FOCUS_MIN_STRENGTH = 0.6    # focus = lowest score with an active pattern ≥ this
```

- [ ] **Step 2: Verify it imports**

Run: `cd backend && uv run python -c "from app import config; print(config.DECAY_FACTOR, config.EWMA_ALPHA)"`
Expected: `0.85 0.35`

- [ ] **Step 3: Commit**

```bash
git add backend/app/config.py
git commit -m "Day 2: consolidation/decay config constants"
```

---

### Task 2: `memory.apply_ops` — the deterministic strength/score core

**Files:**
- Create: `backend/app/memory.py`
- Test: `backend/tests/test_consolidate.py`

- [ ] **Step 1: Write the failing tests (apply_ops math)**

Create `backend/tests/test_consolidate.py`:

```python
"""Tier 2/3 memory math (pure, real SQLite — no mocks) + ops parsing."""

import pytest

from app import config, db, memory


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "t.db")
    db.init_db()
    c = db.connect()
    yield c
    c.close()


def _add_session(conn, note="n"):
    cur = conn.execute(
        "INSERT INTO sessions (raw_note, status) VALUES (?, 'ingested')", (note,)
    )
    return cur.lastrowid


def _ops(new_patterns=None, strengthen=None, resolve=None, ratings=None):
    return {
        "new_patterns": new_patterns or [],
        "strengthen": strengthen or [],
        "resolve": resolve or [],
        "session_ratings": ratings or {},
    }


def test_apply_new_pattern(conn):
    sid = _add_session(conn)
    diff = memory.apply_ops(
        conn, _ops(new_patterns=[{"statement": "s", "dimension": "backhand"}]), [sid]
    )
    assert diff["new"] == 1
    row = conn.execute("SELECT strength, status, reinforced_count, evidence_json FROM patterns").fetchone()
    assert row["strength"] == 0.5
    assert row["status"] == "active"
    assert row["reinforced_count"] == 1
    assert row["evidence_json"] == f"[{sid}]"


def test_apply_strengthen(conn):
    sid = _add_session(conn)
    conn.execute("INSERT INTO patterns (statement, dimension, strength) VALUES ('p','backhand',0.5)")
    diff = memory.apply_ops(conn, _ops(strengthen=[1]), [sid])
    assert diff["reinforced"] == 1
    row = conn.execute("SELECT strength, reinforced_count FROM patterns WHERE id=1").fetchone()
    assert row["strength"] == 0.65
    assert row["reinforced_count"] == 2


def test_apply_decay_untouched(conn):
    sid = _add_session(conn)
    conn.execute("INSERT INTO patterns (statement, dimension, strength) VALUES ('p','serve',0.5)")
    diff = memory.apply_ops(conn, _ops(), [sid])
    assert diff["decayed"] == 1
    assert conn.execute("SELECT strength FROM patterns").fetchone()["strength"] == 0.425


def test_decay_skips_touched(conn):
    sid = _add_session(conn)
    conn.execute("INSERT INTO patterns (statement,dimension,strength) VALUES ('p1','serve',0.5)")
    conn.execute("INSERT INTO patterns (statement,dimension,strength) VALUES ('p3','volley',0.5)")
    memory.apply_ops(
        conn,
        _ops(new_patterns=[{"statement": "p2", "dimension": "forehand"}], strengthen=[1]),
        [sid],
    )
    got = {r["statement"]: r["strength"] for r in conn.execute("SELECT statement, strength FROM patterns")}
    assert got["p1"] == 0.65   # strengthened, not decayed
    assert got["p2"] == 0.5    # brand new, not decayed
    assert got["p3"] == 0.425  # untouched, decayed


def test_fade_floor(conn):
    sid = _add_session(conn)
    conn.execute("INSERT INTO patterns (statement,dimension,strength) VALUES ('p','serve',0.29)")
    diff = memory.apply_ops(conn, _ops(), [sid])
    row = conn.execute("SELECT strength, status FROM patterns").fetchone()
    assert row["strength"] == pytest.approx(0.2465)
    assert row["status"] == "faded"
    assert diff["faded"] == 1


def test_strengthen_reactivates_faded(conn):
    sid = _add_session(conn)
    conn.execute("INSERT INTO patterns (statement,dimension,strength,status) VALUES ('p','serve',0.2,'faded')")
    memory.apply_ops(conn, _ops(strengthen=[1]), [sid])
    row = conn.execute("SELECT strength, status FROM patterns").fetchone()
    assert row["status"] == "active"
    assert row["strength"] == pytest.approx(0.44)


def test_resolve(conn):
    sid = _add_session(conn)
    conn.execute("INSERT INTO patterns (statement,dimension,strength) VALUES ('p','serve',0.5)")
    diff = memory.apply_ops(conn, _ops(resolve=[{"pattern_id": 1, "evidence": "fixed"}]), [sid])
    assert diff["resolved"] == 1
    assert conn.execute("SELECT status FROM patterns").fetchone()["status"] == "resolved"


def test_ewma_score(conn):
    sid = _add_session(conn)
    memory.apply_ops(conn, _ops(ratings={"backhand": 40}), [sid])
    score = conn.execute("SELECT score FROM dimension_scores WHERE dimension='backhand'").fetchone()["score"]
    assert score == 46.5
    assert conn.execute("SELECT COUNT(*) c FROM score_history").fetchone()["c"] == 1


def test_three_reinforcements_reach_083(conn):
    sid = _add_session(conn)
    conn.execute("INSERT INTO patterns (statement,dimension,strength) VALUES ('p','backhand',0.5)")
    for _ in range(3):
        memory.apply_ops(conn, _ops(strengthen=[1]), [sid])
    strength = conn.execute("SELECT strength FROM patterns").fetchone()["strength"]
    assert round(strength, 2) == 0.83


def test_never_reinforced_fades_in_five_runs(conn):
    sid = _add_session(conn)
    conn.execute("INSERT INTO patterns (statement,dimension,strength) VALUES ('p','serve',0.5)")
    for _ in range(5):
        memory.apply_ops(conn, _ops(), [sid])
    assert conn.execute("SELECT status FROM patterns").fetchone()["status"] == "faded"
```

- [ ] **Step 2: Run to verify they fail**

Run: `cd backend && uv run pytest tests/test_consolidate.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.memory'` (or `AttributeError: apply_ops`).

- [ ] **Step 3: Implement `memory.py` (write path)**

Create `backend/app/memory.py`:

```python
"""Tier 2/3 memory: semantic patterns + derived dimension scores.

All strength/score MATH lives here as pure code (no LLM). consolidate.py PROPOSES
ops via Qwen; this module APPLIES them mechanically, so decay is deterministic,
debuggable, and unit-testable with zero mocks. Episodic truth (sessions,
observations) is never touched — patterns and scores are derived views
(PLAN.md §4.1, §9).
"""

import json
import sqlite3

from . import config


def apply_ops(conn: sqlite3.Connection, ops: dict, session_ids: list[int]) -> dict:
    """Apply consolidation ops mechanically and return the diff counts.

    Order matters: strengthen and new_patterns mark patterns as "touched" so the
    decay pass skips them — a pattern seen this run must not fade this run.

    Args:
        conn: request-scoped SQLite connection.
        ops: validated ops dict (consolidate.parse_ops) with keys new_patterns,
            strengthen, resolve, session_ratings.
        session_ids: sessions consumed this run; recorded as pattern evidence and
            (their max) as the score_history session id.

    Returns:
        dict: {new, reinforced, decayed, faded, resolved} counts.
    """
    touched: set[int] = set()
    reinforced = _strengthen(conn, ops["strengthen"], session_ids, touched)
    new = _insert_new(conn, ops["new_patterns"], session_ids, touched)
    decayed, faded = _decay(conn, touched)
    resolved = _resolve(conn, ops["resolve"])
    _score(conn, ops["session_ratings"], max(session_ids))
    return {"new": new, "reinforced": reinforced, "decayed": decayed,
            "faded": faded, "resolved": resolved}


def _strengthen(conn, ids, session_ids, touched) -> int:
    count = 0
    for pid in ids:
        row = conn.execute("SELECT strength, evidence_json FROM patterns WHERE id=?", (pid,)).fetchone()
        if row is None:
            continue
        strength = row["strength"] + config.STRENGTHEN_BOOST * (1 - row["strength"])
        evidence = _merge_evidence(row["evidence_json"], session_ids)
        conn.execute(
            """UPDATE patterns
               SET strength=?, reinforced_count=reinforced_count+1, evidence_json=?,
                   last_reinforced_at=datetime('now'), status='active'
               WHERE id=?""",
            (strength, json.dumps(evidence), pid),
        )
        touched.add(pid)
        count += 1
    return count


def _insert_new(conn, items, session_ids, touched) -> int:
    count = 0
    evidence = json.dumps(sorted(set(session_ids)))
    for item in items:
        cur = conn.execute(
            """INSERT INTO patterns (statement, dimension, strength, reinforced_count, evidence_json, status)
               VALUES (?, ?, ?, 1, ?, 'active')""",
            (item["statement"], item["dimension"], config.NEW_PATTERN_STRENGTH, evidence),
        )
        touched.add(cur.lastrowid)
        count += 1
    return count


def _decay(conn, touched) -> tuple[int, int]:
    decayed = faded = 0
    for row in conn.execute("SELECT id, strength FROM patterns WHERE status='active'").fetchall():
        if row["id"] in touched:
            continue
        strength = row["strength"] * config.DECAY_FACTOR
        status = "faded" if strength < config.FADE_FLOOR else "active"
        conn.execute("UPDATE patterns SET strength=?, status=? WHERE id=?", (strength, status, row["id"]))
        decayed += 1
        if status == "faded":
            faded += 1
    return decayed, faded


def _resolve(conn, items) -> int:
    count = 0
    for item in items:
        conn.execute("UPDATE patterns SET status='resolved' WHERE id=?", (item["pattern_id"],))
        count += 1
    return count


def _score(conn, ratings, score_session_id) -> None:
    for dimension, rating in ratings.items():
        row = conn.execute("SELECT score FROM dimension_scores WHERE dimension=?", (dimension,)).fetchone()
        if row is None:
            continue  # only the six seeded dimensions are scored
        score = config.EWMA_ALPHA * rating + (1 - config.EWMA_ALPHA) * row["score"]
        conn.execute(
            "UPDATE dimension_scores SET score=?, updated_at=datetime('now') WHERE dimension=?",
            (score, dimension),
        )
        conn.execute(
            "INSERT INTO score_history (session_id, dimension, score) VALUES (?, ?, ?)",
            (score_session_id, dimension, score),
        )


def _merge_evidence(evidence_json, session_ids) -> list[int]:
    try:
        existing = json.loads(evidence_json) if evidence_json else []
    except (json.JSONDecodeError, TypeError):
        existing = []
    return sorted(set(existing) | set(session_ids))
```

- [ ] **Step 4: Run to verify the apply_ops tests pass**

Run: `cd backend && uv run pytest tests/test_consolidate.py -q`
Expected: PASS (all apply_ops tests green).

- [ ] **Step 5: Commit**

```bash
git add backend/app/memory.py backend/tests/test_consolidate.py
git commit -m "Day 2: memory.apply_ops — decay/strengthen/resolve/EWMA (pure, tested)"
```

---

### Task 3: `memory` read helpers — patterns, scores, focus

**Files:**
- Modify: `backend/app/memory.py` (append read helpers)
- Test: `backend/tests/test_consolidate.py` (append)

- [ ] **Step 1: Write the failing tests**

Append to `backend/tests/test_consolidate.py`:

```python
def test_get_scores_overall_mean_and_no_focus(conn):
    s = memory.get_scores(conn)
    assert len(s["dimensions"]) == 6
    assert s["overall"] == 50.0
    assert s["focus"] is None


def test_current_focus_lowest_scoring_with_strong_pattern(conn):
    conn.execute("UPDATE dimension_scores SET score=30 WHERE dimension='backhand'")
    conn.execute("UPDATE dimension_scores SET score=60 WHERE dimension='serve'")
    conn.execute("INSERT INTO patterns (statement,dimension,strength,status) VALUES ('b','backhand',0.7,'active')")
    conn.execute("INSERT INTO patterns (statement,dimension,strength,status) VALUES ('s','serve',0.7,'active')")
    assert memory.current_focus(conn) == "backhand"


def test_current_focus_ignores_weak_patterns(conn):
    conn.execute("INSERT INTO patterns (statement,dimension,strength,status) VALUES ('b','backhand',0.4,'active')")
    assert memory.current_focus(conn) is None


def test_list_patterns_hides_faded_by_default(conn):
    conn.execute("INSERT INTO patterns (statement,dimension,strength,status) VALUES ('a','serve',0.7,'active')")
    conn.execute("INSERT INTO patterns (statement,dimension,strength,status) VALUES ('f','volley',0.1,'faded')")
    conn.execute("INSERT INTO patterns (statement,dimension,strength,status,evidence_json) VALUES ('r','slice',0.8,'resolved','[1,2]')")
    default = memory.list_patterns(conn)
    assert {p["statement"] for p in default} == {"a", "r"}
    assert memory.list_patterns(conn)[0]["strength"] >= memory.list_patterns(conn)[-1]["strength"]  # strength desc
    with_faded = memory.list_patterns(conn, include_faded=True)
    assert {p["statement"] for p in with_faded} == {"a", "f", "r"}
    resolved = next(p for p in default if p["statement"] == "r")
    assert resolved["seen"] == 2  # len(evidence)
```

- [ ] **Step 2: Run to verify they fail**

Run: `cd backend && uv run pytest tests/test_consolidate.py -q -k "focus or scores or list_patterns"`
Expected: FAIL — `AttributeError: module 'app.memory' has no attribute 'get_scores'`.

- [ ] **Step 3: Implement the read helpers**

Append to `backend/app/memory.py`:

```python
def list_patterns(conn: sqlite3.Connection, include_faded: bool = False) -> list[dict]:
    """Scouting Report data: active + resolved by default (faded hidden), strength desc."""
    statuses = ("active", "faded", "resolved") if include_faded else ("active", "resolved")
    placeholders = ",".join("?" for _ in statuses)
    rows = conn.execute(
        f"SELECT * FROM patterns WHERE status IN ({placeholders}) ORDER BY strength DESC, id DESC",
        statuses,
    ).fetchall()
    out = []
    for r in rows:
        p = dict(r)
        try:
            evidence = json.loads(p.get("evidence_json") or "[]")
        except (json.JSONDecodeError, TypeError):
            evidence = []
        p["evidence"] = evidence
        p["seen"] = len(evidence)
        out.append(p)
    return out


def get_scores(conn: sqlite3.Connection) -> dict:
    """Six dimension scores + overall (mean) + current focus."""
    rows = conn.execute("SELECT dimension, score FROM dimension_scores ORDER BY dimension").fetchall()
    dims = [{"dimension": r["dimension"], "score": round(r["score"], 1)} for r in rows]
    overall = round(sum(d["score"] for d in dims) / len(dims), 1) if dims else 0.0
    return {"dimensions": dims, "overall": overall, "focus": current_focus(conn)}


def current_focus(conn: sqlite3.Connection) -> str | None:
    """Lowest-scoring dimension that has an active pattern ≥ FOCUS_MIN_STRENGTH."""
    row = conn.execute(
        """SELECT ds.dimension AS dimension
           FROM dimension_scores ds
           WHERE EXISTS (
               SELECT 1 FROM patterns p
               WHERE p.dimension = ds.dimension AND p.status = 'active'
                 AND p.strength >= ?
           )
           ORDER BY ds.score ASC, ds.dimension ASC
           LIMIT 1""",
        (config.FOCUS_MIN_STRENGTH,),
    ).fetchone()
    return row["dimension"] if row else None
```

- [ ] **Step 4: Run to verify they pass**

Run: `cd backend && uv run pytest tests/test_consolidate.py -q`
Expected: PASS (all Task 2 + Task 3 tests green).

- [ ] **Step 5: Commit**

```bash
git add backend/app/memory.py backend/tests/test_consolidate.py
git commit -m "Day 2: memory read helpers — list_patterns, get_scores, current_focus"
```

---

### Task 4: `consolidate.parse_ops` — strict ops contract

**Files:**
- Create: `backend/app/consolidate.py` (parse layer only for now)
- Test: `backend/tests/test_consolidate.py` (append)

- [ ] **Step 1: Write the failing tests**

Append to `backend/tests/test_consolidate.py`:

```python
import json as _json

from app import consolidate


def test_parse_ops_valid():
    raw = _json.dumps({
        "new_patterns": [{"statement": "s", "dimension": "backhand"}],
        "strengthen": [3], "resolve": [], "session_ratings": {"backhand": 40},
    })
    ops = consolidate.parse_ops(raw, {3})
    assert ops["new_patterns"] == [{"statement": "s", "dimension": "backhand"}]
    assert ops["strengthen"] == [3]
    assert ops["session_ratings"] == {"backhand": 40.0}


def test_parse_ops_strips_fences():
    raw = "```json\n{\"new_patterns\":[],\"strengthen\":[],\"resolve\":[],\"session_ratings\":{}}\n```"
    assert consolidate.parse_ops(raw, set()) == {
        "new_patterns": [], "strengthen": [], "resolve": [], "session_ratings": {}}


def test_parse_ops_missing_keys_default_empty():
    assert consolidate.parse_ops("{}", set()) == {
        "new_patterns": [], "strengthen": [], "resolve": [], "session_ratings": {}}


def test_parse_ops_drops_unknown_ids():
    raw = _json.dumps({"strengthen": [3, 9], "resolve": [{"pattern_id": 5, "evidence": "e"}]})
    ops = consolidate.parse_ops(raw, {3})
    assert ops["strengthen"] == [3]
    assert ops["resolve"] == []


def test_parse_ops_unknown_dimension_becomes_general():
    raw = _json.dumps({"new_patterns": [{"statement": "s", "dimension": "dropshot"}]})
    assert consolidate.parse_ops(raw, set())["new_patterns"][0]["dimension"] == "general"


def test_parse_ops_drops_blank_statement():
    raw = _json.dumps({"new_patterns": [{"statement": "  ", "dimension": "serve"}]})
    assert consolidate.parse_ops(raw, set())["new_patterns"] == []


def test_parse_ops_ratings_drop_general_and_clamp():
    raw = _json.dumps({"session_ratings": {"backhand": 150, "general": 50, "serve": -5}})
    assert consolidate.parse_ops(raw, set())["session_ratings"] == {"backhand": 100.0, "serve": 0.0}


def test_parse_ops_garbage_raises():
    with pytest.raises(consolidate.ConsolidationError):
        consolidate.parse_ops("hello not json", set())


def test_parse_ops_non_dict_raises():
    with pytest.raises(consolidate.ConsolidationError):
        consolidate.parse_ops("[1,2,3]", set())
```

- [ ] **Step 2: Run to verify they fail**

Run: `cd backend && uv run pytest tests/test_consolidate.py -q -k parse_ops`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.consolidate'`.

- [ ] **Step 3: Implement `consolidate.py` (parse layer)**

Create `backend/app/consolidate.py`:

```python
"""Consolidation: the memory core's reflection step (PLAN.md §4.1).

One Qwen call per run PROPOSES ops (new/strengthen/resolve/ratings); memory.py
APPLIES the strength math. Cursor-based (nanobot .dream_cursor): each run consumes
only sessions past meta['consolidation_cursor']. Failure never corrupts state — the
run is logged 'failed', the cursor stays put, patterns/scores are untouched.
"""

import json
import re
import sqlite3

from . import config, memory, qwen
from .models import DIMENSIONS, STROKES


class ConsolidationError(ValueError):
    """Raised when the model's consolidation output can't be parsed into ops."""


def parse_ops(raw: str, known_ids: set[int]) -> dict:
    """Parse model output into a validated ops dict.

    Args:
        raw: the model's reply (may be fenced or wrapped in prose).
        known_ids: pattern ids shown to the model; strengthen/resolve ids outside
            this set are dropped (the model can only touch what it saw).

    Returns:
        dict with keys new_patterns, strengthen, resolve, session_ratings.

    Raises:
        ConsolidationError: if `raw` is not a JSON object.
    """
    text = _strip_fences(raw)
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, TypeError) as e:
        raise ConsolidationError(f"not JSON: {e}") from e
    if not isinstance(data, dict):
        raise ConsolidationError("expected a JSON object")
    return {
        "new_patterns": _clean_new_patterns(data.get("new_patterns")),
        "strengthen": _clean_ids(data.get("strengthen"), known_ids),
        "resolve": _clean_resolve(data.get("resolve"), known_ids),
        "session_ratings": _clean_ratings(data.get("session_ratings")),
    }


def _strip_fences(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\n?", "", text)
        text = re.sub(r"\n?```$", "", text)
    return text.strip()


def _coerce_dimension(value: object) -> str:
    s = str(value).strip().lower() if value is not None else "general"
    return s if s in STROKES else "general"


def _clean_new_patterns(value: object) -> list[dict]:
    if not isinstance(value, list):
        return []
    out = []
    for item in value:
        if not isinstance(item, dict):
            continue
        statement = str(item.get("statement", "")).strip()
        if not statement:
            continue
        out.append({"statement": statement, "dimension": _coerce_dimension(item.get("dimension"))})
    return out


def _clean_ids(value: object, known_ids: set[int]) -> list[int]:
    if not isinstance(value, list):
        return []
    out: list[int] = []
    for v in value:
        try:
            pid = int(v)
        except (TypeError, ValueError):
            continue
        if pid in known_ids and pid not in out:
            out.append(pid)
    return out


def _clean_resolve(value: object, known_ids: set[int]) -> list[dict]:
    if not isinstance(value, list):
        return []
    out, seen = [], set()
    for item in value:
        if not isinstance(item, dict):
            continue
        try:
            pid = int(item.get("pattern_id"))
        except (TypeError, ValueError):
            continue
        if pid in known_ids and pid not in seen:
            seen.add(pid)
            out.append({"pattern_id": pid, "evidence": str(item.get("evidence", "")).strip()})
    return out


def _clean_ratings(value: object) -> dict:
    if not isinstance(value, dict):
        return {}
    out = {}
    for dim, rating in value.items():
        d = str(dim).strip().lower()
        if d not in DIMENSIONS:
            continue
        try:
            r = float(rating)
        except (TypeError, ValueError):
            continue
        out[d] = min(100.0, max(0.0, r))
    return out
```

- [ ] **Step 4: Run to verify they pass**

Run: `cd backend && uv run pytest tests/test_consolidate.py -q -k parse_ops`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/consolidate.py backend/tests/test_consolidate.py
git commit -m "Day 2: consolidate.parse_ops — strict ops contract, tested"
```

---

### Task 5: `run_consolidation` + `propose_ops` + prompt (orchestrator)

**Files:**
- Modify: `backend/app/consolidate.py` (append prompt + propose_ops + run_consolidation)

- [ ] **Step 1: Append the orchestrator (no new test yet — Task 7 drives it via the API)**

Append to `backend/app/consolidate.py`:

```python
CONSOLIDATION_SYSTEM = """You maintain an evolving memory of ONE tennis player's game.

You are given NEW OBSERVATIONS from recent sessions and the player's CURRENT PATTERNS
(durable plain-English facts about their game, each with an id, dimension, strength, status).

Propose how the memory should change. Return ONLY a JSON object, no prose, no code fences:

{
  "new_patterns":    [{"statement": "<plain-English fact about the player>", "dimension": "<forehand|backhand|slice|volley|serve|competition|general>"}],
  "strengthen":      [<id of an existing pattern the new observations reinforce>],
  "resolve":         [{"pattern_id": <id>, "evidence": "<why this weakness now looks fixed>"}],
  "session_ratings": {"<dimension>": <0-100 how the player performed on that dimension THIS session>}
}

Rules:
- Prefer strengthening an existing pattern over creating a near-duplicate one.
- Only create a new pattern for something genuinely not already covered.
- resolve a pattern only when the observations show the weakness is now a strength.
- Rate only the dimensions the observations give real evidence for. Omit the rest.
- Statements describe the PLAYER over time ("Backhand slice floats long under depth pressure"),
  not a single session. Write them in English regardless of the note's language.
- Every list may be empty. Return valid JSON only."""


def _build_prompt(observations: list[dict], patterns: list[dict]) -> str:
    obs_lines = []
    for o in observations:
        parts = [f"[session {o['session_id']}]", o["stroke"]]
        if o.get("situation"):
            parts.append(f"situation={o['situation']}")
        if o.get("outcome"):
            parts.append(f"outcome={o['outcome']}")
        if o.get("error_pattern"):
            parts.append(f"error={o['error_pattern']}")
        obs_lines.append(" · ".join(parts))
    pat_lines = [
        f"id={p['id']} [{p['dimension']}] strength={p['strength']:.2f} status={p['status']} :: {p['statement']}"
        for p in patterns
    ]
    return (
        "NEW OBSERVATIONS (since last consolidation):\n"
        + ("\n".join(obs_lines) if obs_lines else "(none)")
        + "\n\nCURRENT PATTERNS:\n"
        + ("\n".join(pat_lines) if pat_lines else "(none yet)")
    )


def propose_ops(observations: list[dict], patterns: list[dict]) -> dict:
    """Ask Qwen to propose consolidation ops; returns a validated ops dict."""
    known_ids = {p["id"] for p in patterns}
    reply = qwen.chat(
        _build_prompt(observations, patterns),
        system=CONSOLIDATION_SYSTEM,
        model=config.QWEN_CHAT_MODEL,
    )
    return parse_ops(reply, known_ids)


def _zero() -> dict:
    return {"new": 0, "reinforced": 0, "decayed": 0, "faded": 0, "resolved": 0}


def run_consolidation(conn: sqlite3.Connection) -> dict:
    """Consolidate all sessions past the cursor into patterns + scores.

    Returns {run_id, cursor_start, cursor_end, status, diff}. No new sessions →
    a zero diff (no decay). LLM/parse failure → the run is logged 'failed', the
    cursor and all patterns/scores are left untouched (safely retryable).
    """
    cursor_start = _get_cursor(conn)
    new_sessions = conn.execute(
        "SELECT id, status FROM sessions WHERE id > ? ORDER BY id", (cursor_start,)
    ).fetchall()
    if not new_sessions:
        return {"run_id": None, "cursor_start": cursor_start, "cursor_end": cursor_start,
                "status": "ok", "diff": _zero()}

    cursor_end = new_sessions[-1]["id"]
    session_ids = [r["id"] for r in new_sessions if r["status"] == "ingested"]
    if not session_ids:
        # New sessions exist but all failed ingestion (no observations). Skip past them.
        _set_cursor(conn, cursor_end)
        return {"run_id": None, "cursor_start": cursor_start, "cursor_end": cursor_end,
                "status": "ok", "diff": _zero()}

    observations = _load_observations(conn, session_ids)
    patterns = _load_patterns(conn)
    try:
        ops = propose_ops(observations, patterns)
    except Exception as e:  # LLM/parse failure — never corrupt memory
        run_id = _log_run(conn, cursor_start, cursor_end, {}, status="failed", error=str(e))
        return {"run_id": run_id, "cursor_start": cursor_start, "cursor_end": cursor_end,
                "status": "failed", "diff": _zero()}

    diff = memory.apply_ops(conn, ops, session_ids)
    run_id = _log_run(conn, cursor_start, cursor_end, diff, status="ok")
    _set_cursor(conn, cursor_end)
    return {"run_id": run_id, "cursor_start": cursor_start, "cursor_end": cursor_end,
            "status": "ok", "diff": diff}


def _get_cursor(conn) -> int:
    row = conn.execute("SELECT value FROM meta WHERE key='consolidation_cursor'").fetchone()
    return int(row["value"]) if row else 0


def _set_cursor(conn, value: int) -> None:
    conn.execute(
        "INSERT INTO meta (key, value) VALUES ('consolidation_cursor', ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (str(value),),
    )


def _load_observations(conn, session_ids) -> list[dict]:
    placeholders = ",".join("?" for _ in session_ids)
    rows = conn.execute(
        f"SELECT session_id, stroke, situation, outcome, error_pattern "
        f"FROM observations WHERE session_id IN ({placeholders}) ORDER BY session_id, id",
        session_ids,
    ).fetchall()
    return [dict(r) for r in rows]


def _load_patterns(conn) -> list[dict]:
    rows = conn.execute(
        "SELECT id, statement, dimension, strength, status FROM patterns "
        "WHERE status IN ('active','faded') ORDER BY id"
    ).fetchall()
    return [dict(r) for r in rows]


def _log_run(conn, cursor_start, cursor_end, ops_applied, status="ok", error=None) -> int:
    cur = conn.execute(
        "INSERT INTO consolidation_runs (cursor_start, cursor_end, ops_json, status, error) "
        "VALUES (?, ?, ?, ?, ?)",
        (cursor_start, cursor_end, json.dumps(ops_applied), status, error),
    )
    return cur.lastrowid
```

- [ ] **Step 2: Verify it imports (no syntax/name errors)**

Run: `cd backend && uv run python -c "from app import consolidate; print(consolidate.run_consolidation, consolidate.propose_ops)"`
Expected: prints two function objects, no traceback.

- [ ] **Step 3: Commit**

```bash
git add backend/app/consolidate.py
git commit -m "Day 2: run_consolidation orchestrator (cursor-based, failure-safe)"
```

---

### Task 6: API endpoints — consolidate, patterns, scores

**Files:**
- Modify: `backend/app/main.py` (add imports + 3 endpoints in the API section, BEFORE the static-serving block)

- [ ] **Step 1: Add the imports**

In `backend/app/main.py`, change the import line:

```python
from . import config, db, qwen, sessions
```

to:

```python
from . import config, consolidate, db, memory, qwen, sessions
```

- [ ] **Step 2: Add the three endpoints**

Insert into `backend/app/main.py` immediately AFTER the existing `list_sessions` endpoint (the `@app.get("/api/sessions")` function) and BEFORE the `# ---- Static frontend` comment block:

```python
@app.post("/api/consolidate")
def consolidate_endpoint(conn: sqlite3.Connection = Depends(db.get_db)):
    """Consolidate sessions past the cursor into patterns + scores; returns the diff."""
    return consolidate.run_consolidation(conn)


@app.get("/api/patterns")
def get_patterns(include_faded: bool = False, conn: sqlite3.Connection = Depends(db.get_db)):
    """Scouting Report: active + resolved patterns (faded hidden unless include_faded)."""
    return memory.list_patterns(conn, include_faded=include_faded)


@app.get("/api/scores")
def get_scores(conn: sqlite3.Connection = Depends(db.get_db)):
    """Dashboard: six dimension scores + overall + current focus."""
    return memory.get_scores(conn)
```

- [ ] **Step 3: Verify the app imports and routes register**

Run: `cd backend && uv run python -c "from app.main import app; print(sorted(r.path for r in app.routes if getattr(r,'path','').startswith('/api')))"`
Expected: includes `/api/consolidate`, `/api/patterns`, `/api/scores`, `/api/sessions`.

- [ ] **Step 4: Commit**

```bash
git add backend/app/main.py
git commit -m "Day 2: /api/consolidate, /api/patterns, /api/scores endpoints"
```

---

### Task 7: API integration tests (mock only at `qwen.chat`)

**Files:**
- Create: `backend/tests/test_consolidate_api.py`

- [ ] **Step 1: Write the failing tests**

Create `backend/tests/test_consolidate_api.py`:

```python
"""Consolidation via the API. Fakes swap at the qwen.chat seam: extraction returns
observations JSON; consolidation returns ops JSON."""

import json

import pytest

from app import db, qwen


def _fake_chat_obs(prompt, *, system=None, model=None, thinking=False):
    return json.dumps([{
        "stroke": "backhand", "situation": "pushed deep", "outcome": "slice sails long",
        "error_pattern": "slice floats long under depth pressure", "confidence": 0.8,
        "source_ref": "slice kept sailing long",
    }])


def _fake_chat_new(prompt, *, system=None, model=None, thinking=False):
    return json.dumps({
        "new_patterns": [{"statement": "Backhand slice floats long under depth pressure", "dimension": "backhand"}],
        "strengthen": [], "resolve": [], "session_ratings": {"backhand": 40},
    })


def _fake_chat_strengthen(prompt, *, system=None, model=None, thinking=False):
    return json.dumps({
        "new_patterns": [], "strengthen": [1], "resolve": [], "session_ratings": {"backhand": 45},
    })


def _fake_chat_bad(prompt, *, system=None, model=None, thinking=False):
    return "not json at all"


def test_consolidate_creates_pattern_and_score(client, monkeypatch):
    monkeypatch.setattr(qwen, "chat", _fake_chat_obs)
    assert client.post("/api/sessions", json={"note": "backhand slice long"}).status_code == 201
    monkeypatch.setattr(qwen, "chat", _fake_chat_new)
    body = client.post("/api/consolidate").json()
    assert body["status"] == "ok"
    assert body["diff"]["new"] == 1
    assert body["cursor_end"] == 1

    pats = client.get("/api/patterns").json()
    assert len(pats) == 1 and pats[0]["statement"].startswith("Backhand slice")

    scores = client.get("/api/scores").json()
    bh = next(d for d in scores["dimensions"] if d["dimension"] == "backhand")
    assert bh["score"] == 46.5  # 0.35*40 + 0.65*50

    assert client.get("/api/health").json()["consolidation_cursor"] == 1


def test_consolidate_no_new_sessions_is_noop(client, monkeypatch):
    monkeypatch.setattr(qwen, "chat", _fake_chat_new)
    body = client.post("/api/consolidate").json()
    assert body["diff"] == {"new": 0, "reinforced": 0, "decayed": 0, "faded": 0, "resolved": 0}
    assert client.get("/api/health").json()["consolidation_cursor"] == 0


def test_consolidate_llm_failure_preserves_state(client, monkeypatch):
    monkeypatch.setattr(qwen, "chat", _fake_chat_obs)
    client.post("/api/sessions", json={"note": "x"})
    monkeypatch.setattr(qwen, "chat", _fake_chat_bad)
    body = client.post("/api/consolidate").json()
    assert body["status"] == "failed"
    assert body["diff"]["new"] == 0
    assert client.get("/api/health").json()["consolidation_cursor"] == 0  # not advanced
    assert client.get("/api/patterns").json() == []  # nothing created

    # A recovered model on retry consolidates the same session (cursor was preserved).
    monkeypatch.setattr(qwen, "chat", _fake_chat_new)
    retry = client.post("/api/consolidate").json()
    assert retry["diff"]["new"] == 1


def test_strengthen_across_two_sessions(client, monkeypatch):
    monkeypatch.setattr(qwen, "chat", _fake_chat_obs)
    client.post("/api/sessions", json={"note": "backhand slice long"})
    monkeypatch.setattr(qwen, "chat", _fake_chat_new)
    client.post("/api/consolidate")  # pattern id 1, strength 0.5

    monkeypatch.setattr(qwen, "chat", _fake_chat_obs)
    client.post("/api/sessions", json={"note": "backhand slice long again"})
    monkeypatch.setattr(qwen, "chat", _fake_chat_strengthen)
    body = client.post("/api/consolidate").json()
    assert body["diff"]["reinforced"] == 1

    pat = client.get("/api/patterns").json()[0]
    assert pat["strength"] == 0.65  # 0.5 + 0.3*(1-0.5)
    assert pat["seen"] == 2         # evidence from both sessions


def test_patterns_include_faded_flag(client):
    conn = db.connect()
    conn.execute("INSERT INTO patterns (statement,dimension,strength,status) VALUES ('old','serve',0.1,'faded')")
    conn.commit()
    conn.close()
    assert client.get("/api/patterns").json() == []
    assert len(client.get("/api/patterns?include_faded=1").json()) == 1


@pytest.mark.live
def test_live_two_sessions_build_a_pattern(client):
    """Real Qwen: two notes on the same weakness produce a reinforced backhand pattern."""
    client.post("/api/sessions", json={"note": "Backhand slice kept sailing long when pushed deep."})
    client.post("/api/consolidate")
    client.post("/api/sessions", json={"note": "Again my backhand slice floated long under pressure."})
    r = client.post("/api/consolidate").json()
    assert r["status"] == "ok"
    pats = client.get("/api/patterns").json()
    assert any(p["dimension"] == "backhand" for p in pats)
```

- [ ] **Step 2: Run to verify the fast tests fail, then pass**

Run: `cd backend && uv run pytest tests/test_consolidate_api.py -q`
Expected: PASS (Tasks 5–6 already implement the endpoints). The `live` test is deselected by default (`-m 'not live'` in pyproject).

If any fail, fix the implementation from Tasks 5–6 (not the tests) until green.

- [ ] **Step 3: Run the whole fast suite (no regressions)**

Run: `cd backend && uv run pytest -q`
Expected: PASS — Day-1's 16 tests + all new Day-2 tests.

- [ ] **Step 4: Commit**

```bash
git add backend/tests/test_consolidate_api.py
git commit -m "Day 2: consolidation API tests — happy path, no-op, failure, strengthen, faded"
```

---

### Task 8: Live end-to-end verification (real Qwen)

**Files:** none (verification only)

- [ ] **Step 1: Run the live test (requires `QWENCLOUD_API_KEY`)**

Run: `cd backend && uv run pytest tests/test_consolidate_api.py -m live -o addopts="" -q`
Expected: PASS — real `qwen3.7-plus` returns parseable ops; a backhand pattern appears. If it flakes on model formatting, tighten `CONSOLIDATION_SYSTEM` (Task 5), not the test.

- [ ] **Step 2: Manual smoke against a running server (optional but recommended)**

```bash
cd backend && uv run uvicorn app.main:app --port 8000 &
# in another shell:
curl -s -XPOST localhost:8000/api/sessions -H 'Content-Type: application/json' -d '{"note":"Backhand slice sailed long under pressure. Serve felt great."}' >/dev/null
curl -s -XPOST localhost:8000/api/consolidate | python -m json.tool
curl -s localhost:8000/api/patterns | python -m json.tool
curl -s localhost:8000/api/scores | python -m json.tool
```
Expected: consolidate returns a non-zero diff; patterns shows a backhand pattern at strength 0.5; scores shows backhand moved off 50 with a focus set once strength ≥ 0.6.

Note: use the sandbox background-Python + no-proxy opener workaround if `curl`/localhost is blocked in this environment.

---

### Task 9: Frontend — minimal "Rally updated its notes" diff banner

**Files:**
- Modify: `frontend/src/App.tsx`

- [ ] **Step 1: Add the diff formatter (module scope, above `export default function App`)**

Insert after the `interface Session { … }` block in `frontend/src/App.tsx`:

```tsx
function formatDiff(d: Record<string, number>): string {
  const parts: string[] = []
  if (d.new) parts.push(`${d.new} new`)
  if (d.reinforced) parts.push(`${d.reinforced} reinforced`)
  if (d.faded) parts.push(`${d.faded} fading`)
  if (d.resolved) parts.push(`✓ ${d.resolved} improved`)
  return parts.length
    ? `Rally updated its notes: ${parts.join(' · ')}`
    : 'Rally updated its notes: no new patterns yet'
}
```

- [ ] **Step 2: Add banner state**

Below `const [error, setError] = useState<string | null>(null)` add:

```tsx
  const [banner, setBanner] = useState<string | null>(null)
```

- [ ] **Step 3: Trigger consolidation after a successful log, and set the banner**

In `submit`, replace this block:

```tsx
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
      setNote('')
      setPlayedAt('')
      await refresh()
```

with:

```tsx
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
      setNote('')
      setPlayedAt('')
      const cons = await fetch('/api/consolidate', { method: 'POST' })
      if (cons.ok) setBanner(formatDiff((await cons.json()).diff))
      await refresh()
```

- [ ] **Step 4: Render the banner between the form and the journal**

Immediately after the closing `</form>` tag and before the `<section className="space-y-4">` journal block, insert:

```tsx
        {banner && (
          <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2 text-sm text-emerald-800">
            {banner}
          </div>
        )}
```

- [ ] **Step 5: Verify the frontend builds**

Run: `cd frontend && npm run build`
Expected: `tsc -b && vite build` completes with no type errors.

- [ ] **Step 6: Commit**

```bash
git add frontend/src/App.tsx
git commit -m "Day 2: journal diff banner — 'Rally updated its notes'"
```

---

### Task 10: Seed replay — curated subset + per-session consolidation

**Files:**
- Modify: `backend/scripts/seed.py`

- [ ] **Step 1: Add `--consolidate` and `--lessons` flags + per-session consolidation**

In `backend/scripts/seed.py`, add two arguments after the existing `--start` argument:

```python
    parser.add_argument("--consolidate", action="store_true",
                        help="run POST /api/consolidate after each session (evolve memory incrementally)")
    parser.add_argument("--lessons", type=str, default=None,
                        help="comma-separated lesson numbers to replay (curated demo subset)")
```

- [ ] **Step 2: Filter rows to the curated lessons (after the existing `rows = [...]` load, before slicing by start/limit)**

Replace:

```python
    rows = [json.loads(line) for line in SEED.read_text().splitlines() if line.strip()]
    rows = rows[args.start : (args.start + args.limit) if args.limit else None]
```

with:

```python
    rows = [json.loads(line) for line in SEED.read_text().splitlines() if line.strip()]
    if args.lessons:
        wanted = {int(x) for x in args.lessons.split(",") if x.strip()}
        rows = [r for r in rows if r["lesson"] in wanted]
    rows = rows[args.start : (args.start + args.limit) if args.limit else None]
```

- [ ] **Step 3: Consolidate after each session when requested**

Inside the loop, after the block that prints the ingest result line (the `print(f"[{args.start + i + 1}/...")` call), add:

```python
        if args.consolidate:
            creq = urllib.request.Request(f"{args.base_url}/api/consolidate", data=b"", method="POST")
            try:
                with opener.open(creq, timeout=120) as cresp:
                    diff = json.loads(cresp.read())["diff"]
                print(f"      consolidated: {diff['new']} new · {diff['reinforced']} reinforced · "
                      f"{diff['faded']} fading · {diff['resolved']} resolved")
            except Exception as e:
                print(f"      consolidate error: {e}")
```

- [ ] **Step 4: Update the module docstring usage examples**

Add these lines to the `Usage:` block in the module docstring:

```python
    python scripts/seed.py --lessons 15,31,44,55,70,88 --consolidate   # curated demo: evolving memory
    python scripts/seed.py --consolidate                               # full corpus through the loop
```

- [ ] **Step 5: Verify the script parses (no live calls)**

Run: `cd backend && uv run python scripts/seed.py --help`
Expected: help text shows `--consolidate` and `--lessons`.

- [ ] **Step 6: Commit**

```bash
git add backend/scripts/seed.py
git commit -m "Day 2: seed replay — curated --lessons + per-session --consolidate"
```

> **Curation note (do during Task 11 verification, not blocking):** run `--lessons` against a scratch DB and read `/api/patterns` + the per-session diffs to pick the 8–12 lessons that tell the clearest arc (one weakness that recurs, strengthens, then resolves). Finalize the id list in the README demo command. Placeholder list above (`15,31,44,55,70,88`) is a starting point, not verified.

---

### Task 11: Docs — PLAN status log + README memory section

**Files:**
- Modify: `PLAN.md` (append a Day-2 status-log entry)
- Modify: `README.md` (add a memory-core note; document the new endpoints)

- [ ] **Step 1: Append the Day-2 status entry to `PLAN.md`**

Add after the last status-log bullet block (the Day-1 entry ending "…`check_same_thread=False`…"):

```markdown

**Sat Jul 4 — Day 2 (memory core) done:**
- ✅ `consolidate.run_consolidation`: cursor-based (reads only `sessions.id > cursor`,
  advances after); one `qwen3.7-plus` call proposes strict ops
  (`new_patterns/strengthen/resolve/session_ratings`), code applies all math.
- ✅ `memory.apply_ops` (pure, no LLM): strength 0.5 new · `+=0.3×(1−s)` strengthen ·
  `×0.85` decay on untouched actives · `<0.25` → faded · resolve → resolved · EWMA
  `0.35×rating+0.65×score` scores + history. Order guarantees new/strengthened
  patterns never decay the same run.
- ✅ Failure-safe: parse/LLM error logs `consolidation_runs status='failed'`, leaves
  cursor + patterns + scores untouched (retryable) — the nanobot raw-fallback discipline.
- ✅ `POST /api/consolidate` (returns the diff), `GET /api/patterns`
  (faded hidden), `GET /api/scores` (six dims + overall + focus); journal shows a
  "Rally updated its notes: N new · N reinforced · N fading" banner after each log.
- ✅ Seed replay gained `--lessons` (curated subset) + `--consolidate` (per-session)
  so a demo corpus evolves memory incrementally, one `consolidation_runs` row per session.
- ✅ TDD: pattern-math + parse-ops unit tests (real SQLite, no mocks) incl. the PLAN
  demo numbers (never-reinforced → faded in ~5 runs; 3× → 0.83; EWMA 40 → 46.5); API
  tests faking `qwen.chat` (happy/no-op/failure/strengthen/faded) + one `-m live` e2e.
```

- [ ] **Step 2: Add a memory-core note to `README.md`**

Add a short subsection under the existing architecture/memory notes (place near where Day-1 ingestion is described) — match the README's existing heading style:

```markdown
### Memory core (Day 2)

After a session is logged, `POST /api/consolidate` runs the reflection step: a single
Qwen call proposes ops against the current patterns; `app/memory.py` applies the strength
math deterministically (decay `×0.85`, strengthen `+=0.3×(1−s)`, fade floor `0.25`, new
`0.5`) and updates EWMA dimension scores (`0.35×rating + 0.65×score`). It is cursor-based
(reads only sessions past `meta.consolidation_cursor`), idempotent, and failure-safe (a
bad model reply is logged and skipped, never corrupting memory). Read via `GET /api/patterns`
(the Scouting Report) and `GET /api/scores` (dimension scores + overall + current focus).
```

- [ ] **Step 3: Run the full suite once more**

Run: `cd backend && uv run pytest -q`
Expected: PASS.

- [ ] **Step 4: Commit**

```bash
git add PLAN.md README.md
git commit -m "Day 2: document memory core in PLAN status log + README"
```

---

## Self-Review

**Spec coverage** (each spec section → task):
- §3 modules (memory.py / consolidate.py) → Tasks 2–5.
- §4 run_consolidation flow + no-op + failed-session skip + failure handling → Task 5; verified Task 7.
- §5 ops contract + parse_ops → Task 4.
- §6 apply_ops order/math + on-read overall/focus → Tasks 2–3.
- §7 config block → Task 1.
- §8 endpoints → Task 6.
- §9 diff banner → Task 9.
- §10 curated seed replay → Task 10.
- §11 testing → Tasks 2,3,4,7,8.
- §12 risks (prompt quality, token budget, on-read derivation) → prompt in Task 5, cursor guarantees in Task 5, on-read in Task 3.

**Placeholder scan:** none in code steps. The one explicit deferral (exact curated lesson ids) is called out as a non-blocking verification note in Task 10, with a starting list — not a code placeholder.

**Type/name consistency:** `apply_ops(conn, ops, session_ids)`, `parse_ops(raw, known_ids)`, `run_consolidation(conn)`, `list_patterns(conn, include_faded)`, `get_scores(conn)`, `current_focus(conn)`, `propose_ops(observations, patterns)` — signatures match across tasks and tests. Diff keys `{new, reinforced, decayed, faded, resolved}` are consistent in `memory.apply_ops`, `_zero()`, the API tests, and `formatDiff`. Ops keys `{new_patterns, strengthen, resolve, session_ratings}` consistent across parse_ops, apply_ops, prompt, and fakes.
