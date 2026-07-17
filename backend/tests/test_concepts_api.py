"""API tests for the slow loop: POST /api/concepts/consolidate + GET /api/concepts.

Qwen is faked at the qwen.chat seam; DB and app stack are real.
"""

import json

from app import qwen


def _seed_pattern(client, statement, dimension="forehand", severity=0.5):
    # patterns are created by consolidation, but for a focused API test we insert directly
    from app import config, db
    db.init_db(config.DEV_USER_ID)  # no request has been made yet to trigger lazy init
    conn = db.connect(config.DEV_USER_ID)
    pid = conn.execute(
        "INSERT INTO patterns (statement, dimension, severity, status) VALUES (?, ?, ?, 'active')",
        (statement, dimension, severity),
    ).lastrowid
    conn.commit()
    conn.close()
    return pid


def test_consolidate_concepts_and_read_tree(client, monkeypatch):
    p1 = _seed_pattern(client, "core is loose", "forehand", 0.5)
    p2 = _seed_pattern(client, "core loose on serve", "serve", 0.5)
    monkeypatch.setattr(qwen, "chat", lambda *a, **kw: json.dumps({
        "new_concept": [{"label": "core_engagement", "framework": "trunk_stability",
                         "pattern_ids": [p1, p2]}],
        "assign": [],
    }))
    diff = client.post("/api/concepts/consolidate").json()["diff"]
    assert diff == {"assigned": 0, "created": 1}

    tree = client.get("/api/concepts").json()
    assert len(tree) == 1
    concept = tree[0]
    assert concept["label"] == "core_engagement"
    assert concept["framework"] == "trunk_stability"
    assert concept["valence_state"] == "weakness"
    assert {m["id"] for m in concept["members"]} == {p1, p2}


def test_consolidate_concepts_noop_when_empty(client):
    out = client.post("/api/concepts/consolidate").json()
    assert out["diff"] == {"assigned": 0, "created": 0}
    assert client.get("/api/concepts").json() == []
