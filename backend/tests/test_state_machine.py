"""Pure pattern state machine (§5): reduce_evidence + pattern_transition.

One test per transition-table cell. No DB, no mocks — these are pure functions.
Constants: BOOST=0.3, DECAY=0.85, FLOOR=0.25, K=2, S=2, M=3.
"""

import pytest

from app import config
from app.consolidate import Consolidator


def _state(status="active", severity=0.5, reinforced=1, improvement=0, relapse=0, since=0):
    return {
        "status": status,
        "severity": severity,
        "reinforced_count": reinforced,
        "improvement_count": improvement,
        "relapse_count": relapse,
        "runs_since_last_issue": since,
        "last_change": None,
    }


def _obs(evidence_type, recurrence=False):
    return {"evidence_type": evidence_type, "recurrence_marker": recurrence}


# ── reduce_evidence ──────────────────────────────────────────────────────────

def test_reduce_priority_issue_dominates():
    kind, recur = Consolidator.reduce_evidence([_obs("reminder"), _obs("issue"), _obs("improvement")])
    assert kind == "issue"


def test_reduce_improvement_over_reminder():
    assert Consolidator.reduce_evidence([_obs("reminder"), _obs("improvement")])[0] == "improvement"


def test_reduce_recurrence_is_any():
    assert Consolidator.reduce_evidence([_obs("issue"), _obs("issue", recurrence=True)])[1] is True


def test_reduce_empty_is_neutral():
    # an unmentioned pattern reduces to the no-signal token, neutral
    assert Consolidator.reduce_evidence([]) == ("neutral", False)


def test_reduce_neutral_only_stays_neutral():
    # neutral carries no signal about a weakness → the no-signal outcome
    assert Consolidator.reduce_evidence([_obs("neutral"), _obs("neutral")]) == ("neutral", False)


def test_reduce_neutral_ignored_when_valenced_present():
    assert Consolidator.reduce_evidence([_obs("neutral"), _obs("reminder")])[0] == "reminder"


# ── issue column ─────────────────────────────────────────────────────────────

def test_issue_on_active_reinforces():
    r = Consolidator.pattern_transition(_state("active", 0.5, since=2), "issue", False)
    assert r["status"] == "active" and r["last_change"] == "reinforced"
    assert r["severity"] == pytest.approx(0.65)
    assert r["reinforced_count"] == 2
    assert r["runs_since_last_issue"] == 0


def test_issue_with_recurrence_on_active_relapses():
    # the player's own regression language ("又回去啦") relapses a still-live weakness
    r = Consolidator.pattern_transition(_state("active", 0.5), "issue", True)
    assert r["status"] == "active" and r["last_change"] == "relapsed"
    assert r["relapse_count"] == 1


def test_issue_on_resolved_relapses():
    r = Consolidator.pattern_transition(_state("resolved", 0.4), "issue", False)
    assert r["status"] == "active" and r["last_change"] == "relapsed"
    assert r["relapse_count"] == 1


def test_issue_on_faded_reactivates_without_recurrence():
    r = Consolidator.pattern_transition(_state("faded", 0.2), "issue", False)
    assert r["status"] == "active" and r["last_change"] == "reactivated"
    assert r["relapse_count"] == 0


def test_issue_on_faded_with_recurrence_relapses():
    r = Consolidator.pattern_transition(_state("faded", 0.2), "issue", True)
    assert r["status"] == "active" and r["last_change"] == "relapsed"
    assert r["relapse_count"] == 1


# ── improvement column ───────────────────────────────────────────────────────

def test_improvement_enters_resolving():
    r = Consolidator.pattern_transition(_state("active", 0.6), "improvement", False)
    assert r["status"] == "resolving" and r["last_change"] == "improving"
    assert r["improvement_count"] == 1
    assert r["runs_since_last_issue"] == 1


def test_improvement_reaches_resolved_after_K():
    # improvement_count 1 → 2 (K) and runs_since_last_issue 1 → 2 (S)
    r = Consolidator.pattern_transition(_state("resolving", 0.6, improvement=1, since=1), "improvement", False)
    assert r["status"] == "resolved" and r["last_change"] == "resolved"


def test_improvement_on_resolved_is_noop():
    r = Consolidator.pattern_transition(_state("resolved", 0.4), "improvement", False)
    assert r["last_change"] is None


def test_improvement_revives_faded_to_resolving():
    r = Consolidator.pattern_transition(_state("faded", 0.2), "improvement", False)
    assert r["status"] == "resolving" and r["last_change"] == "improving"


# ── reminder / neutral column ────────────────────────────────────────────────

def test_reminder_holds_active_without_boost():
    r = Consolidator.pattern_transition(_state("active", 0.5, since=0), "reminder", False)
    assert r["status"] == "active" and r["last_change"] == "reinforced"
    assert r["severity"] == pytest.approx(0.5)          # held, not boosted
    assert r["reinforced_count"] == 2                    # a reminder is a revisit
    assert r["runs_since_last_issue"] == 1


def test_reminder_only_streak_starts_fading():
    r = Consolidator.pattern_transition(_state("active", 0.5, since=config.REMINDER_ONLY_DECAY_M), "reminder", False)
    assert r["last_change"] == "fading"
    assert r["severity"] == pytest.approx(0.425)


def test_neutral_is_non_signal_decays_active():
    # neutral is the no-signal token: no boost, no reinforced bump — decays as untouched
    r = Consolidator.pattern_transition(_state("active", 0.5, since=0), "neutral", False)
    assert r["reinforced_count"] == 1
    assert r["last_change"] == "fading"
    assert r["severity"] == pytest.approx(0.425)


def test_reminder_on_resolved_is_noop():
    assert Consolidator.pattern_transition(_state("resolved", 0.4), "reminder", False)["last_change"] is None


def test_reminder_reactivates_faded():
    r = Consolidator.pattern_transition(_state("faded", 0.2), "reminder", False)
    assert r["status"] == "active" and r["last_change"] == "reactivated"
    assert r["severity"] >= config.FADE_FLOOR           # lifted so it doesn't instantly re-fade


# ── no-signal column (neutral: a neutral-only mention or an unmentioned pattern) ─

def test_neutral_crosses_floor_to_faded():
    r = Consolidator.pattern_transition(_state("active", 0.28), "neutral", False)
    assert r["status"] == "faded" and r["last_change"] == "faded"


def test_neutral_on_resolved_is_noop():
    r = Consolidator.pattern_transition(_state("resolved", 0.4), "neutral", False)
    assert r["last_change"] is None and r["severity"] == pytest.approx(0.4)


def test_neutral_resolving_confirms_resolved_after_silence():
    r = Consolidator.pattern_transition(_state("resolving", 0.5, improvement=config.RESOLVE_IMPROVEMENTS_K,
                                  since=config.RESOLVE_SILENT_RUNS_S - 1), "neutral", False)
    assert r["status"] == "resolved" and r["last_change"] == "resolved"


def test_never_reinforced_fades_in_five_runs():
    # PLAN demo number preserved: 0.5 decays to <0.25 after 5 no-signal runs.
    s = _state("active", config.NEW_PATTERN_SEVERITY)
    for _ in range(4):
        s = Consolidator.pattern_transition(s, "neutral", False)
        assert s["status"] == "active"
    s = Consolidator.pattern_transition(s, "neutral", False)
    assert s["status"] == "faded"
