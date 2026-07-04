"""Text ingestion: Qwen structured extraction of Observations from a session note.

The extraction contract (PLAN.md §4.1): the model returns a JSON array of
observations grounded in the note, with source_ref quoting the note verbatim.
Parsing is deliberately separate from the model call so it can be tested
without the network, and so a video ingestor can reuse it unchanged.
"""

import json
import re

from pydantic import ValidationError

from . import config, qwen
from .models import STROKES, Observation


class IngestError(Exception):
    """Raised when the model output cannot be parsed into observations."""


EXTRACTION_SYSTEM = f"""You are a tennis coach's analyst. You turn a player's freeform \
session note into structured observations.

Return ONLY a JSON array (no prose, no markdown fences). Each element:
  {{"stroke": one of {list(STROKES)},
    "situation": short context like "under pressure" or "second serve", or null,
    "outcome": what happened, or null,
    "error_pattern": the recurring mistake if the note shows one, or null,
    "confidence": 0.0-1.0, how clearly the note supports this observation,
    "source_ref": short verbatim quote from the note this came from}}

Rules:
- Only extract what the note actually says; never invent. Fewer, well-grounded
  observations beat many speculative ones.
- Use "competition" for match-play/mental observations, "general" if nothing fits.
- Notes may be in any language. Write situation/outcome/error_pattern in ENGLISH;
  source_ref stays a verbatim quote in the note's original language.
- Empty array [] is the correct answer for a note with no tennis content."""


def parse_observations(raw: str) -> list[Observation]:
    """Parse model output into Observations; raise IngestError on anything else."""
    text = raw.strip()
    fenced = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.DOTALL)
    if fenced:
        text = fenced.group(1)
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise IngestError(f"model output is not JSON: {e}") from e
    if isinstance(data, dict) and isinstance(data.get("observations"), list):
        data = data["observations"]
    if not isinstance(data, list):
        raise IngestError("model output is not a JSON array of observations")
    try:
        return [Observation.model_validate(item) for item in data]
    except ValidationError as e:
        raise IngestError(f"observation failed validation: {e}") from e


def extract(note: str) -> tuple[list[Observation], str]:
    """Run Qwen extraction on a note; returns (observations, model_used)."""
    model = config.QWEN_CHAT_MODEL
    reply = qwen.chat(f"Session note:\n{note}", system=EXTRACTION_SYSTEM, model=model)
    return parse_observations(reply), model
