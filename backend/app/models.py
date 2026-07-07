"""Core data shapes shared across ingestion, memory, and the API."""

from pydantic import BaseModel, field_validator

# The six scored dimensions plus 'general' for observations that fit none.
DIMENSIONS = ("forehand", "backhand", "slice", "volley", "serve", "competition")
STROKES = DIMENSIONS + ("general",)

# Valence of a single observation (§3): what KIND of evidence a note line is.
EVIDENCE_TYPES = ("issue", "improvement", "reminder", "neutral")
INTENSITIES = ("low", "high")

# Durable pattern lifecycle (§5.1). 'resolving' = accumulating improvement, not yet fixed.
STATUSES = ("active", "resolving", "resolved", "faded")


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
