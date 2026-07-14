"""In-memory daily token budget (beta launch §2.2).

A single process-wide counter that resets at the start of each calendar day
(server local time). Not persisted: a restart clears the day's count, which is
acceptable for a beta guardrail. `consume` is the enforcement seam — every LLM
call routes its token usage through it, and a False return means the caller
should refuse further work today.
"""

import logging
from datetime import date

from . import config

logger = logging.getLogger(__name__)


class TokenBudget:
    """Process-wide daily token counter with calendar-day rollover."""

    def __init__(self) -> None:
        self._date = date.today().isoformat()
        self._used = 0

    def _rollover(self) -> None:
        today = date.today().isoformat()
        if self._date != today:
            self._date = today
            self._used = 0

    def consume(self, tokens: int) -> bool:
        """Record `tokens` of usage; return False (without recording) if it would exceed today's budget."""
        self._rollover()
        if self._used + tokens > config.DAILY_TOKEN_BUDGET:
            return False
        self._used += tokens
        if self._used >= config.TOKEN_BUDGET_WARN_RATIO * config.DAILY_TOKEN_BUDGET:
            logger.warning(
                "Daily token budget at %d/%d (%.0f%%)",
                self._used, config.DAILY_TOKEN_BUDGET,
                100 * self._used / config.DAILY_TOKEN_BUDGET,
            )
        return True

    def used(self) -> int:
        """Today's token spend (applies a rollover check first)."""
        self._rollover()
        return self._used

    def remaining(self) -> int:
        """Tokens left in today's budget (never negative)."""
        return max(0, config.DAILY_TOKEN_BUDGET - self.used())

    def snapshot(self) -> dict:
        """Return {used, budget, date} for the admin usage endpoint."""
        return {"used": self.used(), "budget": config.DAILY_TOKEN_BUDGET, "date": self._date}


# Process-wide singleton shared by every LLM call and the admin endpoint.
budget = TokenBudget()
