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
