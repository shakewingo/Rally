"""Day 3: pre-session briefing.

Deterministic context assembly (pure SQL over Day-2 memory) + one Qwen reasoning call.
The advice is LLM-generated but reasons over the CONSOLIDATED memory (patterns + scores),
never raw session logs — a bounded ~1-2k-token packet regardless of history length. Every
briefing is stored with its context (context_json) for traceability (PLAN.md §4.1).
"""

import json
import sqlite3

from . import config, memory, prompts, qwen


def assemble_context(conn: sqlite3.Connection) -> dict:
    """Build the bounded memory packet the briefing reasons over (no raw notes)."""
    patterns = memory.list_patterns(conn)  # active + resolved, strength desc
    active = [p for p in patterns if p["status"] == "active"][: config.BRIEFING_TOP_PATTERNS]
    resolved = [p for p in patterns if p["status"] == "resolved"]
    scores = memory.get_scores(conn)
    deltas = memory.recent_score_deltas(conn)
    return {
        "focus": scores["focus"],
        "overall": scores["overall"],
        "patterns": [
            {"statement": p["statement"], "dimension": p["dimension"],
             "seen": p["seen"], "strength": round(p["strength"], 2)}
            for p in active
        ],
        "resolved": [
            {"statement": p["statement"], "dimension": p["dimension"]} for p in resolved
        ],
        "scores": [
            {"dimension": d["dimension"], "score": d["score"],
             "delta": deltas.get(d["dimension"], 0.0)}
            for d in scores["dimensions"]
        ],
    }


def _render_packet(ctx: dict) -> str:
    """Render the packet as compact text for the model (never includes raw session notes)."""
    return prompts.render("briefing_user.jinja", ctx=ctx)


def generate_briefing(conn: sqlite3.Connection) -> dict:
    """Assemble memory, generate the briefing, store it, and return it with its grounding."""
    ctx = assemble_context(conn)
    reply = qwen.chat(
        _render_packet(ctx),
        system=prompts.render("briefing_system.jinja"),
        model=config.QWEN_CHAT_MODEL,
    )
    content = (reply or "").strip()
    cur = conn.execute(
        "INSERT INTO briefings (content, context_json) VALUES (?, ?)",
        (content, json.dumps(ctx)),
    )
    return {"briefing_id": cur.lastrowid, "content": content, "grounded_in": ctx}


def latest_briefing(conn: sqlite3.Connection) -> dict | None:
    """The most recent stored briefing, with its grounding, or None."""
    row = conn.execute(
        "SELECT id, content, context_json, created_at FROM briefings ORDER BY id DESC LIMIT 1"
    ).fetchone()
    if row is None:
        return None
    return {"briefing_id": row["id"], "content": row["content"],
            "grounded_in": json.loads(row["context_json"]), "created_at": row["created_at"]}
