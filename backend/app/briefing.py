"""Day 3: pre-session briefing.

Deterministic context assembly (pure SQL over Day-2 memory) + one Qwen reasoning call.
The advice is LLM-generated but reasons over the CONSOLIDATED memory (patterns + scores),
never raw session logs — a bounded ~1-2k-token packet regardless of history length. Every
briefing is stored with its context (context_json) for traceability (PLAN.md §4.1).
"""

import json
import sqlite3

from . import config, memory, qwen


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
    lines = [f"Overall score: {ctx['overall']}/100",
             f"Current focus: {ctx['focus'] or 'none yet'}",
             "", "PATTERNS (strongest first):"]
    if ctx["patterns"]:
        for p in ctx["patterns"]:
            lines.append(f"- [{p['dimension']}] {p['statement']} (seen {p['seen']}x, strength {p['strength']})")
    else:
        lines.append("- (none yet - memory is still thin)")
    lines += ["", "DIMENSION SCORES (0-100, change vs last session):"]
    for s in ctx["scores"]:
        d = s["delta"]
        arrow = "up" if d > 0 else ("down" if d < 0 else "flat")
        lines.append(f"- {s['dimension']}: {s['score']} ({arrow} {abs(d)})")
    if ctx["resolved"]:
        lines += ["", "RESOLVED (fixed weaknesses - wins to celebrate):"]
        for r in ctx["resolved"]:
            lines.append(f"- [{r['dimension']}] {r['statement']}")
    return "\n".join(lines)
