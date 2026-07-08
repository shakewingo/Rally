"""Core data shapes shared across ingestion, memory, and the API.

The three closed vocabularies that drive the memory state machine live here as
`StrEnum`s so every module references one canonical definition instead of loose
string literals (a typo becomes an AttributeError). Members ARE strings, so they
drop straight into SQL params, dict keys, JSON, and `== "active"` comparisons.
"""

from enum import StrEnum

from pydantic import BaseModel, field_validator

# The six scored dimensions plus 'general' for observations that fit none.
DIMENSIONS = ("forehand", "backhand", "slice", "volley", "serve", "competition")
STROKES = DIMENSIONS + ("general",)

INTENSITIES = ("low", "high")

# The mechanism axis (§4): a small, fixed, coach-agnostic set of "frameworks" — the
# body fundamentals that transfer across strokes. Emergent per-user concepts each dock
# into exactly one of these; the top level is fixed so scoring/radar stay stable.
FRAMEWORKS = (
    "trunk_stability",       # core engagement, posture, scapular set
    "kinetic_chain",         # rotation-first sequencing, takeback, shoulder drive, follow-through
    "footwork_positioning",  # weight transfer, foot plant, split step, recovery
    "contact_timing",        # ball tracking, contact point, rhythm
    "serve_mechanics",       # toss, jump, hip drive, arm extension
)


class Evidence(StrEnum):
    """Valence of a single observation (§3): what kind of evidence a note line is.

    Also the state machine's input vocabulary — `reduce_evidence` collapses a
    pattern's mentions this run to one member. `NEUTRAL` is the no-signal token:
    an observation that says nothing about a weakness, and equally the reduction
    of a pattern that was unmentioned this run (both decay like an untouched one).
    """

    ISSUE = "issue"
    IMPROVEMENT = "improvement"
    REMINDER = "reminder"
    NEUTRAL = "neutral"


class Status(StrEnum):
    """Durable pattern lifecycle (§5.1)."""

    ACTIVE = "active"
    RESOLVING = "resolving"
    RESOLVED = "resolved"
    FADED = "faded"


class Change(StrEnum):
    """A pattern's per-run lifecycle event (§5.1) — stamped on `last_change`,
    doubles as the key set of the consolidation diff counts."""

    NEW = "new"
    REINFORCED = "reinforced"
    IMPROVING = "improving"
    RESOLVED = "resolved"
    RELAPSED = "relapsed"
    REACTIVATED = "reactivated"
    FADING = "fading"
    FADED = "faded"


# The valid observation evidence types (the model validator coerces to these).
EVIDENCE_TYPES = tuple(Evidence)
# Every lifecycle state — the set shown to the model and scanned by consolidation.
LIFECYCLE_STATUSES = tuple(Status)


class Observation(BaseModel):
    """One normalized fact extracted from a session, whatever the modality.

    This is the seam of the architecture: everything downstream (episodic
    store, consolidation, retrieval) consumes Observations and never knows
    whether they came from text or video.
    """

    stroke: str
    situation: str | None = None
    outcome: str | None = None
    error_pattern: str | None = None
    confidence: float = 0.5
    source_ref: str | None = None
    evidence_type: str = "neutral"
    recurrence_marker: bool = False
    intensity: str = "low"

    @field_validator("stroke", mode="before")
    @classmethod
    def coerce_unknown_stroke(cls, v: object) -> str:
        s = str(v).strip().lower() if v is not None else "general"
        return s if s in STROKES else "general"

    @field_validator("confidence", mode="before")
    @classmethod
    def clamp_confidence(cls, v: object) -> float:
        if v is None:
            return 0.5
        return min(1.0, max(0.0, float(v)))

    @field_validator("evidence_type", mode="before")
    @classmethod
    def coerce_evidence_type(cls, v: object) -> str:
        s = str(v).strip().lower() if v is not None else "neutral"
        return s if s in EVIDENCE_TYPES else "neutral"

    @field_validator("intensity", mode="before")
    @classmethod
    def coerce_intensity(cls, v: object) -> str:
        s = str(v).strip().lower() if v is not None else "low"
        return s if s in INTENSITIES else "low"

    @field_validator("recurrence_marker", mode="before")
    @classmethod
    def coerce_recurrence(cls, v: object) -> bool:
        if isinstance(v, str):
            return v.strip().lower() in ("true", "1", "yes")
        return bool(v)
