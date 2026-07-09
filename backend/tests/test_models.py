"""Observation data-shape + valence coercion (pure, no network/DB)."""

from app.models import EVIDENCE_TYPES, Observation


def test_evidence_fields_default_when_absent():
    o = Observation(stroke="forehand")
    assert o.evidence_type == "neutral"
    assert o.recurrence_marker is False
    assert o.intensity == "low"


def test_evidence_type_coerced_to_known_or_neutral():
    assert Observation(stroke="serve", evidence_type="ISSUE").evidence_type == "issue"
    assert Observation(stroke="serve", evidence_type="banana").evidence_type == "neutral"
    assert set(EVIDENCE_TYPES) == {"issue", "improvement", "reminder", "neutral"}


def test_intensity_and_recurrence_coercion():
    assert Observation(stroke="serve", intensity="HIGH").intensity == "high"
    assert Observation(stroke="serve", intensity="loud").intensity == "low"
    assert Observation(stroke="serve", recurrence_marker="true").recurrence_marker is True
    assert Observation(stroke="serve", recurrence_marker=None).recurrence_marker is False
