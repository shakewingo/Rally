"""MemoryAgent: the composition root that ties the memory-core tiers together.

One request-scoped facade holding the three tier objects — the episodic store
(Tier 1 truth), the consolidator (reflection / write), and the memory reader
(Tier 2/3 derived views) — plus the pre-session briefing, which reasons (one Qwen
call) over the bounded packet the reader assembles. `main.py` depends on this
single object, so endpoints read as `agent.memory.list_patterns()`,
`agent.consolidator.run()`, `agent.episodes.log_session(...)`.
"""

import json
import sqlite3

from . import config, qwen
from .consolidate import Consolidator
from .memory import Memory
from .sessions import EpisodicStore


class MemoryAgent:
    """Composition root over one request-scoped connection."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self.episodes = EpisodicStore(conn)
        self.consolidator = Consolidator(conn)
        self.memory = Memory(conn)

    def brief(self) -> dict:
        """Assemble memory, generate the briefing, store it, return it with its grounding."""
        ctx = self.memory.briefing_context()
        reply = qwen.chat(
            qwen.render_prompt("briefing_user.jinja", ctx=ctx),
            system=qwen.render_prompt("briefing_system.jinja"),
            model=config.QWEN_CHAT_MODEL,
        )
        content = (reply or "").strip()
        cur = self.conn.execute(
            "INSERT INTO briefings (content, context_json) VALUES (?, ?)",
            (content, json.dumps(ctx)),
        )
        return {"briefing_id": cur.lastrowid, "content": content, "grounded_in": ctx}

    def latest_brief(self) -> dict | None:
        """The most recent stored briefing, with its grounding, or None."""
        row = self.conn.execute(
            "SELECT id, content, context_json, created_at FROM briefings ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        return {"briefing_id": row["id"], "content": row["content"],
                "grounded_in": json.loads(row["context_json"]), "created_at": row["created_at"]}
