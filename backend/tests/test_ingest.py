"""Unit tests for observation parsing — pure functions, no network."""

import pytest

from app.ingest import IngestError, parse_observations
from app.models import Observation
from app.sessions import EpisodicStore


def test_insert_observations_persists_valence(conn):
    sid = conn.execute("INSERT INTO sessions (source, raw_note) VALUES ('text', 'n')").lastrowid
    EpisodicStore(conn)._insert_observations(sid, [
        Observation(stroke="backhand", evidence_type="issue",
                    recurrence_marker=True, intensity="high"),
    ])
    row = conn.execute(
        "SELECT evidence_type, recurrence_marker, intensity FROM observations WHERE session_id=?",
        (sid,),
    ).fetchone()
    assert row["evidence_type"] == "issue"
    assert row["recurrence_marker"] == 1
    assert row["intensity"] == "high"


def test_parses_json_array_of_observations():
    raw = """[
        {"stroke": "backhand", "situation": "pushed deep", "outcome": "slice sails long",
         "error_pattern": "slice floats long under depth pressure", "confidence": 0.8,
         "source_ref": "slice kept sailing long"},
        {"stroke": "serve", "situation": null, "outcome": "strong day, ~6 aces",
         "error_pattern": null, "confidence": 0.9, "source_ref": "Serve felt great"}
    ]"""
    obs = parse_observations(raw)
    assert len(obs) == 2
    assert obs[0].stroke == "backhand"
    assert obs[0].error_pattern == "slice floats long under depth pressure"
    assert obs[1].stroke == "serve"
    assert obs[1].situation is None
    assert obs[1].confidence == 0.9


def test_strips_markdown_fences():
    raw = '```json\n[{"stroke": "volley", "outcome": "crisp", "confidence": 0.7}]\n```'
    obs = parse_observations(raw)
    assert len(obs) == 1
    assert obs[0].stroke == "volley"


def test_accepts_object_wrapped_in_observations_key():
    raw = '{"observations": [{"stroke": "forehand", "outcome": "heavy topspin", "confidence": 0.6}]}'
    obs = parse_observations(raw)
    assert len(obs) == 1
    assert obs[0].stroke == "forehand"


def test_unknown_stroke_coerced_to_general():
    raw = '[{"stroke": "smash", "outcome": "clean overheads", "confidence": 0.7}]'
    obs = parse_observations(raw)
    assert obs[0].stroke == "general"


def test_confidence_clamped_to_unit_interval():
    raw = """[
        {"stroke": "serve", "outcome": "x", "confidence": 1.7},
        {"stroke": "serve", "outcome": "y", "confidence": -0.2}
    ]"""
    obs = parse_observations(raw)
    assert obs[0].confidence == 1.0
    assert obs[1].confidence == 0.0


def test_missing_confidence_defaults_to_half():
    raw = '[{"stroke": "serve", "outcome": "solid"}]'
    obs = parse_observations(raw)
    assert obs[0].confidence == 0.5


def test_empty_array_is_valid():
    assert parse_observations("[]") == []


def test_garbage_raises_ingest_error():
    with pytest.raises(IngestError):
        parse_observations("Sorry, I cannot help with that.")


def test_non_list_json_raises_ingest_error():
    with pytest.raises(IngestError):
        parse_observations('{"stroke": "serve"}')
