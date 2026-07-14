"""Daily token budget counter — in-memory, date-rollover reset."""

from app import config
from app.budget import TokenBudget


def test_consume_within_budget_returns_true(monkeypatch):
    monkeypatch.setattr(config, "DAILY_TOKEN_BUDGET", 1000)
    b = TokenBudget()
    assert b.consume(400) is True
    assert b.used() == 400
    assert b.remaining() == 600


def test_consume_over_budget_returns_false_and_does_not_add(monkeypatch):
    monkeypatch.setattr(config, "DAILY_TOKEN_BUDGET", 1000)
    b = TokenBudget()
    assert b.consume(700) is True
    assert b.consume(700) is False   # would exceed → rejected
    assert b.used() == 700           # rejected spend not counted


def test_rollover_resets_on_new_day(monkeypatch):
    monkeypatch.setattr(config, "DAILY_TOKEN_BUDGET", 1000)
    b = TokenBudget()
    b.consume(900)
    b._date = "2000-01-01"           # force a stale date to simulate rollover
    assert b.used() == 0             # rollover check zeroes the counter
    assert b.consume(900) is True


def test_snapshot_shape(monkeypatch):
    monkeypatch.setattr(config, "DAILY_TOKEN_BUDGET", 5000)
    b = TokenBudget()
    b.consume(1200)
    snap = b.snapshot()
    assert snap["used"] == 1200
    assert snap["budget"] == 5000
    assert isinstance(snap["date"], str) and len(snap["date"]) == 10