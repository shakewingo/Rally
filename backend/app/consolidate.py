"""Consolidation: the memory core's reflection step (PLAN.md §4.1).

One Qwen call per run PROPOSES ops (new/strengthen/resolve/ratings); memory.py
APPLIES the strength math. Cursor-based (nanobot .dream_cursor): each run consumes
only sessions past meta['consolidation_cursor']. Failure never corrupts state — the
run is logged 'failed', the cursor stays put, patterns/scores are untouched.
"""

import json
import re
import sqlite3

from . import config, memory, prompts, qwen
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


def _build_prompt(observations: list[dict], patterns: list[dict]) -> str:
    return prompts.render("consolidation_user.jinja", observations=observations, patterns=patterns)


def propose_ops(observations: list[dict], patterns: list[dict]) -> dict:
    """Ask Qwen to propose consolidation ops; returns a validated ops dict."""
    known_ids = {p["id"] for p in patterns}
    reply = qwen.chat(
        _build_prompt(observations, patterns),
        system=prompts.render("consolidation_system.jinja"),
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
