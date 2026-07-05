"""Prompt templates: all LLM prompt text lives in backend/prompts/*.jinja and is
loaded through one Jinja2 environment, so prompts are edited as files (no Python
escaping) and the code stays free of long inline strings.
"""

from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

_PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"

_env = Environment(
    loader=FileSystemLoader(_PROMPTS_DIR),
    trim_blocks=True,
    lstrip_blocks=True,
    undefined=StrictUndefined,  # a missing variable is a bug, not a silent blank
    keep_trailing_newline=False,
)


def render(name: str, **context) -> str:
    """Render a prompt template by filename (e.g. 'briefing_system.jinja')."""
    return _env.get_template(name).render(**context).strip()
