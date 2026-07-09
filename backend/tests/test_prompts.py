"""Jinja2 prompt loading (app/prompts.py + backend/prompts/*.jinja)."""

import pytest
from jinja2 import UndefinedError

from app import qwen
from app.models import STROKES


def test_render_static_template():
    text = qwen.render_prompt("pattern_system.jinja")
    assert "JSON object" in text


def test_render_with_vars():
    text = qwen.render_prompt("extraction_system.jinja", strokes=list(STROKES))
    assert "backhand" in text and "JSON array" in text


def test_missing_variable_raises():
    # StrictUndefined: a missing template variable is a bug, not a silent blank.
    with pytest.raises(UndefinedError):
        qwen.render_prompt("extraction_system.jinja")  # `strokes` not provided


def test_pattern_user_renders_one_line_per_observation():
    obs = [
        {"id": 10, "session_id": 1, "stroke": "backhand", "situation": None, "outcome": "long",
         "error_pattern": None, "evidence_type": "issue"},
        {"id": 11, "session_id": 2, "stroke": "serve", "situation": None, "outcome": "aces",
         "error_pattern": None, "evidence_type": "improvement"},
    ]
    out = qwen.render_prompt("pattern_user.jinja", observations=obs, patterns=[])
    assert "obs=10 [session 1] backhand · type=issue · outcome=long" in out
    assert "obs=11 [session 2] serve · type=improvement · outcome=aces" in out
    assert "(none yet)" in out  # no patterns


def test_extraction_prompt_documents_valence_fields():
    sys = qwen.render_prompt("extraction_system.jinja", strokes=["forehand", "serve"])
    for key in ("evidence_type", "recurrence_marker", "intensity"):
        assert key in sys
    assert "issue" in sys and "improvement" in sys and "reminder" in sys


def test_video_prompt_documents_valence_fields():
    sys = qwen.render_prompt("video_extraction_system.jinja", strokes=["forehand"])
    assert "evidence_type" in sys


def test_briefing_user_omits_raw_notes():
    ctx = {
        "focus": {"stroke": None, "framework": None},
        "frameworks": [],
        "patterns": {"active": [], "resolved": [], "relapsed": []},
        "scores": [{"dimension": "serve", "score": 50.0, "delta": 0.0}],
    }
    out = qwen.render_prompt("briefing_user.jinja", ctx=ctx)
    assert "memory is still thin" in out
    assert "serve: 50.0" in out
