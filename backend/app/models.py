"""Core data shapes shared across ingestion, memory, and the API."""

from pydantic import BaseModel, field_validator

# The six scored dimensions plus 'general' for observations that fit none.
DIMENSIONS = ("forehand", "backhand", "slice", "volley", "serve", "competition")
STROKES = DIMENSIONS + ("general",)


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
