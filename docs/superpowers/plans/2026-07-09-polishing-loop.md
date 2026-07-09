# Polishing Loop Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a reusable CLI harness (`polish.py`) that inspects, judges, generates mock data for, and diffs the three-tier memory pipeline, then use it for a systematic fix pass over the real seed data.

**Architecture:** A single CLI script (`backend/scripts/polish.py`) reusing `MemoryAgent` for pipeline access, with judge prompts as jinja templates in `backend/prompts/`. Snapshots are JSON files in `data/polish/snapshots/<attempt-id>/`. Mock data generation uses Qwen with persona-specific prompts. The fix pass runs the harness over curated seed data, identifies issues by tier, applies isolated fixes, and documents before/after improvement.

**Tech Stack:** Python (same env as backend), Qwen API (qwen-plus for production, qwen-max for judging), Jinja2 for prompts, JSON snapshots.

## Global Constraints

- All code lives in the existing project; no new dependencies beyond what's already in `backend/`.
- Judge model defaults to `qwen-max` (configurable via `--judge-model`).
- Snapshots saved under `data/polish/snapshots/` (gitignored — generated data).
- Mock data saved under `data/mock/` (gitignored — generated data).
- Follow existing code patterns: `seed_inspect.py` for CLI structure, `consolidate.py` for LLM call/parse pattern, existing jinja templates for prompt style.
- CLI runs from `backend/`: `uv run python scripts/polish.py <command>`.

---

### Task 1: CLI skeleton + snapshot I/O

**Files:**
- Create: `backend/scripts/polish.py`

**Interfaces:**
- Produces: `snapshot_dir(attempt_id: str) -> Path`, `write_snapshot(attempt_id: str, tier: str, data: Any) -> None`, `read_snapshot(attempt_id: str, tier: str) -> dict | None`, `write_log(attempt_id: str, entry: dict) -> None`, `read_log(attempt_id: str) -> list[dict]`

- [ ] **Step 1: Create `backend/scripts/polish.py` with argument parser and snapshot I/O helpers**

```python
"""Polish harness — evaluate, analyze, and improve the three-tier memory pipeline.

Usage (run from backend/):
    uv run python scripts/polish.py inspect --lessons 15,16,47 --fresh
    uv run python scripts/polish.py judge --attempt-id baseline --judge-model qwen-max
    uv run python scripts/polish.py gen --persona beginner --count 10 --language cn
    uv run python scripts/polish.py diff baseline fix-extraction-prompt
    uv run python scripts/polish.py report
"""

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

ROOT = Path(__file__).resolve().parent.parent.parent  # project root
SNAPSHOT = ROOT / "data" / "polish" / "snapshots"
MOCK = ROOT / "data" / "mock"
SEED = ROOT / "data" / "seed_sessions.jsonl"


def snapshot_dir(attempt_id: str) -> Path:
    """Return the attempt's snapshot directory, creating parents if needed."""
    d = SNAPSHOT / attempt_id
    d.mkdir(parents=True, exist_ok=True)
    return d


def write_snapshot(attempt_id: str, tier: str, data: object) -> None:
    """Write one tier's snapshot as formatted JSON."""
    path = snapshot_dir(attempt_id) / f"{tier}.json"
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False, default=str))


def read_snapshot(attempt_id: str, tier: str) -> dict | None:
    """Read one tier's snapshot, or None if missing."""
    path = snapshot_dir(attempt_id) / f"{tier}.json"
    if not path.exists():
        return None
    return json.loads(path.read_text())


def write_log(attempt_id: str, entry: dict) -> None:
    """Append an entry to the pipeline log for this attempt."""
    path = snapshot_dir(attempt_id) / "pipeline-log.jsonl"
    with path.open("a") as f:
        f.write(json.dumps(entry, default=str) + "\n")


def read_log(attempt_id: str) -> list[dict]:
    """Read all pipeline log entries for this attempt."""
    path = snapshot_dir(attempt_id) / "pipeline-log.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)

    # inspect
    pi = sub.add_parser("inspect", help="Run pipeline and snapshot every tier")
    pi.add_argument("--lessons", help="Comma-separated lesson numbers from seed_sessions.jsonl")
    pi.add_argument("--mock-dir", help="Path to mock sessions directory (data/mock/<persona>)")
    pi.add_argument("--limit", type=int, default=None)
    pi.add_argument("--start", type=int, default=0)
    pi.add_argument("--fresh", action="store_true", help="Wipe DB before running")
    pi.add_argument("--no-brief", action="store_true", help="Skip briefing generation")
    pi.add_argument("--attempt-id", default=None, help="Snapshot dir name (default: auto-generated)")

    # judge
    pj = sub.add_parser("judge", help="Judge a snapshot with a stronger model")
    pj.add_argument("--attempt-id", required=True)
    pj.add_argument("--judge-model", default="qwen-max")
    pj.add_argument("--tier", choices=["extraction", "pattern", "concept", "briefing", "all"],
                    default="all")

    # gen
    pg = sub.add_parser("gen", help="Generate mock sessions")
    pg.add_argument("--persona", required=True, help="e.g. beginner-cn, intermediate-en, advanced-en")
    pg.add_argument("--count", type=int, default=10)
    pg.add_argument("--language", default="cn", choices=["cn", "en", "mixed"])
    pg.add_argument("--cadence", type=float, default=2.0, help="Sessions per week")

    # diff
    pd = sub.add_parser("diff", help="Compare two snapshots")
    pd.add_argument("before", help="Attempt id for baseline")
    pd.add_argument("after", help="Attempt id for comparison")

    # report
    pr = sub.add_parser("report", help="Generate markdown report across all attempts")
    pr.add_argument("--output", default=None, help="Output file (default: stdout)")

    return ap


def main():
    ap = build_parser()
    args = ap.parse_args()
    handlers = {
        "inspect": cmd_inspect,
        "judge": cmd_judge,
        "gen": cmd_gen,
        "diff": cmd_diff,
        "report": cmd_report,
    }
    handlers[args.command](args)


# Stub handlers (filled in later tasks)
def cmd_inspect(args): pass
def cmd_judge(args): pass
def cmd_gen(args): pass
def cmd_diff(args): pass
def cmd_report(args): pass


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Verify the CLI parses correctly**

Run: `uv run python scripts/polish.py --help`
Expected: usage message with inspect/judge/gen/diff/report subcommands.

Run: `uv run python scripts/polish.py inspect --help`
Expected: inspect-specific help with --lessons, --mock-dir, etc.

- [ ] **Step 3: Verify snapshot I/O works**

Run from Python (one-liner test):
```bash
uv run python -c "
import sys; sys.path.insert(0,'.')
from scripts.polish import write_snapshot, read_snapshot, write_log, read_log, snapshot_dir
import shutil
d = snapshot_dir('_test')
write_snapshot('_test', '01-test', {'a':1})
assert read_snapshot('_test', '01-test') == {'a':1}
write_log('_test', {'step': 1})
write_log('_test', {'step': 2})
assert len(read_log('_test')) == 2
shutil.rmtree(d)
print('PASS')
"
```
Expected: PASS

- [ ] **Step 4: Commit**

```bash
git add backend/scripts/polish.py
git commit -m "feat(polish): CLI skeleton + snapshot I/O helpers"
```

---

### Task 2: `inspect` command — run pipeline, snapshot every tier

**Files:**
- Modify: `backend/scripts/polish.py`

**Interfaces:**
- Consumes: `snapshot_dir`, `write_snapshot`, `write_log` from Task 1
- Produces: `cmd_inspect(args)` implementation

- [ ] **Step 1: Implement `cmd_inspect` — session selection + pipeline run + snapshot writes**

Replace the stub `cmd_inspect` in polish.py with:

```python
def _select_sessions(lessons: str | None, mock_dir: str | None, start: int, limit: int | None) -> list[dict]:
    """Pick which sessions to seed: from seed_sessions.jsonl or a mock directory."""
    if mock_dir:
        mock_path = Path(mock_dir)
        if not mock_path.is_absolute():
            mock_path = MOCK / mock_dir
        jl = mock_path / "sessions.jsonl"
        if not jl.exists():
            raise SystemExit(f"mock file not found: {jl}")
        rows = [json.loads(line) for line in jl.read_text().splitlines() if line.strip()]
    else:
        rows = [json.loads(line) for line in SEED.read_text().splitlines() if line.strip()]

    if lessons:
        wanted = {int(x) for x in lessons.split(",") if x.strip()}
        rows = [r for r in rows if r.get("lesson") in wanted]
    return rows[start : (start + limit) if limit else None]


def _wipe_db(conn) -> None:
    """Clear and re-initialize the DB."""
    from app import db as dbm
    conn.execute("PRAGMA foreign_keys=OFF")
    for (t,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
        conn.execute(f"DELETE FROM {t}")
    conn.execute("DELETE FROM sqlite_sequence")
    conn.commit()
    conn.execute("PRAGMA foreign_keys=ON")
    dbm.init_db()


def _attempt_id(args) -> str:
    if args.attempt_id:
        return args.attempt_id
    ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    src = "mock" if getattr(args, "mock_dir", None) else "seed"
    return f"{src}-{ts}"


def cmd_inspect(args):
    """Run the full pipeline and snapshot every intermediate result."""
    from app import db as dbm
    from app.agent import MemoryAgent
    from app.ingest import parse_observations
    from app import qwen, config
    from app.models import STROKES, FRAMEWORKS
    from app.consolidate import Consolidator

    rows = _select_sessions(
        getattr(args, "lessons", None),
        getattr(args, "mock_dir", None),
        getattr(args, "start", 0),
        getattr(args, "limit", None),
    )
    if not rows:
        raise SystemExit("no matching sessions found")

    dbm.init_db()
    conn = dbm.connect()
    agent = MemoryAgent(conn)
    aid = _attempt_id(args)

    if args.fresh:
        _wipe_db(conn)
        print(f"DB wiped (--fresh). Attempt: {aid}")

    # --- Per-session pipeline ---
    all_observations = []  # across all sessions, for snapshot
    pattern_runs = []      # per-run ops + prompts

    print(f"\n── INGEST + FAST LOOP ({len(rows)} sessions) ──")
    for r in rows:
        note = r.get("note", "")
        lesson = r.get("lesson", r.get("session", "?"))
        played_at = r.get("played_at", "")

        # Extraction
        system_prompt = qwen.render_prompt("extraction_system.jinja", strokes=list(STROKES))
        user_prompt = qwen.render_prompt("extraction_user.jinja", note=note)
        reply = qwen.chat(user_prompt, system=system_prompt, model=config.QWEN_CHAT_MODEL)
        observations = parse_observations(reply)

        # Log session
        sid = agent.episodes.log_session(note, played_at)
        conn.commit()

        n_obs = len(observations)
        all_observations.append({
            "session_id": sid, "lesson": lesson, "played_at": played_at,
            "note": note, "observations": [o.model_dump() for o in observations],
        })

        # Fast loop: pattern consolidation
        pattern_system = qwen.render_prompt("pattern_system.jinja")
        # Re-run propose_ops manually to capture the exact prompt + reply
        consolidator = Consolidator(conn)
        obs_for_llm = consolidator._load_observations([sid])
        pats_for_llm = consolidator._load_patterns()
        pattern_user = qwen.render_prompt("pattern_user.jinja",
                                          observations=obs_for_llm, patterns=pats_for_llm)
        pattern_reply = qwen.chat(pattern_user, system=pattern_system, model=config.QWEN_CHAT_MODEL)
        pattern_ops = Consolidator.parse_ops(
            pattern_reply,
            {p["id"] for p in pats_for_llm},
            {o["id"] for o in obs_for_llm},
        )
        diff = consolidator.apply_ops(pattern_ops, [sid])
        conn.commit()

        pattern_runs.append({
            "session_id": sid, "lesson": lesson,
            "system_prompt": pattern_system,
            "user_prompt": pattern_user,
            "raw_reply": pattern_reply,
            "parsed_ops": pattern_ops,
            "diff": diff,
        })
        nz = {str(k): v for k, v in diff.items() if v}
        print(f"  lesson {str(lesson):>3} ({played_at}) s{sid} → {n_obs} obs; {nz or 'no change'}")

    # --- Concept clustering (slow loop) ---
    print(f"\n── SLOW LOOP (concept clustering) ──")
    unclustered = consolidator._load_unclustered_patterns()
    concepts = consolidator._load_concepts()

    concept_system = qwen.render_prompt("concept_system.jinja", frameworks=list(FRAMEWORKS))
    concept_user = qwen.render_prompt("concept_user.jinja",
                                      patterns=unclustered, concepts=concepts)
    concept_reply = qwen.chat(concept_user, system=concept_system, model=config.QWEN_CHAT_MODEL)
    concept_ops = Consolidator.parse_concept_ops(
        concept_reply,
        {p["id"] for p in unclustered},
        {c["id"] for c in concepts},
    )
    concept_diff = consolidator.apply_concept_ops(concept_ops)
    conn.commit()

    concept_run = {
        "system_prompt": concept_system,
        "user_prompt": concept_user,
        "raw_reply": concept_reply,
        "parsed_ops": concept_ops,
        "diff": concept_diff,
    }
    print(f"  {concept_diff}")

    # --- Briefing ---
    briefing_run = None
    if not getattr(args, "no_brief", False):
        print(f"\n── BRIEFING ──")
        from app import qwen, config
        ctx = agent.memory.briefing_context()
        brief_system = qwen.render_prompt("briefing_system.jinja")
        brief_user = qwen.render_prompt("briefing_user.jinja", ctx=ctx)
        brief_reply = qwen.chat(brief_user, system=brief_system, model=config.QWEN_CHAT_MODEL)
        content = (brief_reply or "").strip()
        conn.execute(
            "INSERT INTO briefings (content, context_json) VALUES (?, ?)",
            (content, json.dumps(ctx)),
        )
        conn.commit()
        briefing_run = {
            "system_prompt": brief_system,
            "user_prompt": brief_user,
            "raw_reply": brief_reply,
            "content": content,
            "context": ctx,
        }
        print(f"  {content[:200]}...")

    # --- Write snapshots ---
    scores = agent.memory.get_scores()
    focus = agent.memory.get_focus()
    frameworks = agent.memory.framework_health()
    all_patterns = agent.memory.list_patterns(include_faded=True)
    all_concepts = agent.memory.list_concepts()

    write_snapshot(aid, "01-observations", all_observations)
    write_snapshot(aid, "02-patterns", all_patterns)
    write_snapshot(aid, "03-pattern-runs", pattern_runs)
    write_snapshot(aid, "04-concepts", all_concepts)
    write_snapshot(aid, "05-concept-run", concept_run)
    write_snapshot(aid, "06-scores", {"scores": scores, "focus": focus, "frameworks": frameworks})
    if briefing_run:
        write_snapshot(aid, "07-briefing", briefing_run)

    conn.close()
    print(f"\nSnapshots saved to {snapshot_dir(aid)}")
```

- [ ] **Step 2: Verify inspect runs end-to-end with live data**

Run: `uv run python scripts/polish.py inspect --lessons 15,16,21 --fresh`
Expected: 3 sessions ingested, patterns created, concepts clustered, briefing generated, snapshots written to `data/polish/snapshots/seed-*/`.

Verify: `ls data/polish/snapshots/seed-*/` shows `01-observations.json`, `02-patterns.json`, etc.

- [ ] **Step 3: Verify snapshot content is valid**

Run: `uv run python -c "
import sys; sys.path.insert(0,'.')
from scripts.polish import read_snapshot
import glob
dirs = sorted(glob.glob('data/polish/snapshots/seed-*'))
d = dirs[-1]
obs = read_snapshot(d.split('/')[-1], '01-observations')
print(f'{len(obs)} sessions, first has {len(obs[0][\"observations\"])} obs')
assert len(obs) == 3
# Verify prompt capture
runs = read_snapshot(d.split('/')[-1], '03-pattern-runs')
assert len(runs) == 3
assert 'user_prompt' in runs[0]
assert 'raw_reply' in runs[0]
print('PASS')
"`

- [ ] **Step 4: Commit**

```bash
git add backend/scripts/polish.py
git commit -m "feat(polish): inspect command — full pipeline with prompt capture"
```

---

### Task 3: Judge prompts — 4 tier-specific jinja templates

**Files:**
- Create: `backend/prompts/judge_extraction_system.jinja`
- Create: `backend/prompts/judge_pattern_system.jinja`
- Create: `backend/prompts/judge_concept_system.jinja`
- Create: `backend/prompts/judge_briefing_system.jinja`

**Interfaces:**
- Produces: 4 jinja templates renderable via `qwen.render_prompt("judge_extraction_system.jinja", ...)`

- [ ] **Step 1: Create extraction judge prompt**

```jinja
{# backend/prompts/judge_extraction_system.jinja #}
You are a quality evaluator for a tennis coaching observation extraction system. Your job is to
judge how well the system extracted structured observations from a player's freeform session note.

You are given:
1. The SESSION NOTE (raw player text)
2. The SYSTEM PROMPT that governed extraction
3. The EXTRACTED OBSERVATIONS (the system's output)

For EACH observation, evaluate:
- **evidence_type_correct**: Does the evidence_type (issue/improvement/reminder/neutral) correctly
  reflect what the note says? A pure imperative cue with no fault/win language should be
  "reminder", not "issue". A stated problem should be "issue". A claimed improvement should be
  "improvement".
- **error_pattern_specific**: Is the error_pattern specific to what the note describes, not vague
  or generic?
- **recurrence_marker_correct**: If the note has regression language (又/回去/反而/老毛病/again/
  back to/regressed), was recurrence_marker correctly set to true? If no such language, was it
  correctly false?
- **invented**: Does the observation invent details not present in the note?

For the OVERALL extraction:
- **coverage**: Did the system miss meaningful observations the note contains? List each missed item.
- **precision**: Did the system invent any observations not supported by the note? List each.

Return ONLY a JSON object (no prose, no code fences):
{
  "score": 0-100,
  "per_observation": [
    {
      "observation_index": 0,
      "evidence_type_correct": true,
      "evidence_type_expected": "issue",
      "error_pattern_specific": true,
      "recurrence_marker_correct": true,
      "invented": false,
      "notes": "brief explanation if any issue"
    }
  ],
  "coverage": {"missed": ["mechanism X not extracted despite being clearly stated"], "score": 0-100},
  "precision": {"invented": ["invented detail Y"], "score": 0-100},
  "overall_notes": "summary assessment"
}
```

- [ ] **Step 2: Create pattern matching judge prompt**

```jinja
{# backend/prompts/judge_pattern_system.jinja #}
You are a quality evaluator for a tennis memory consolidation system. Your job is to judge how
well the system matched new observations to existing patterns and created new patterns.

You are given:
1. The NEW OBSERVATIONS (each with evidence_type, stroke, error_pattern)
2. The EXISTING PATTERNS before this run (each with statement, dimension, severity, status)
3. The SYSTEM PROMPT that governed the matching
4. The SYSTEM'S OUTPUT: matches (observation→pattern links) and new_patterns

Evaluate:
- **Match accuracy**: For each match, does the observation genuinely describe the same mechanism
  as the pattern? A match linking "core disengages" observation to "left shoulder drops" pattern
  is wrong.
- **Unmatched review**: Are there observations that SHOULD have been matched to an existing
  pattern but were left unmatched?
- **Pattern narrowness**: Each new_pattern should describe ONE specific mechanism. Flag any
  pattern that bundles multiple distinct mechanisms (e.g. "Core and shoulder issues in movement").
- **Near-duplicates**: Are any new_patterns near-duplicates of existing patterns or each other?
  Two patterns about the same specific mechanism ("left shoulder drops during movement" and
  "left shoulder not braced when moving") are duplicates even if worded differently.
- **Appropriate creation**: Should any new_pattern have been a match to an existing pattern instead?

Return ONLY a JSON object (no prose, no code fences):
{
  "score": 0-100,
  "match_accuracy": {
    "score": 0-100,
    "wrong_matches": [{"observation_id": 1, "pattern_id": 2, "reason": "different mechanisms"}]
  },
  "unmatched_observations": {
    "should_have_matched": [{"observation_id": 3, "pattern_id": 5, "reason": "same mechanism"}],
    "score": 0-100
  },
  "new_patterns": {
    "score": 0-100,
    "too_broad": [{"pattern_index": 0, "bundles": ["mechanism A", "mechanism B"]}],
    "near_duplicates": [{"pattern_index": 1, "duplicate_of": "existing pattern id 3 or new pattern index 0"}],
    "should_be_match": [{"pattern_index": 2, "existing_pattern_id": 4}]
  },
  "overall_notes": "summary assessment"
}
```

- [ ] **Step 3: Create concept clustering judge prompt**

```jinja
{# backend/prompts/judge_concept_system.jinja #}
You are a quality evaluator for a tennis memory concept-clustering system. Your job is to judge
how well the system grouped unclustered patterns into framework concepts.

You are given:
1. The UNCLUSTERED PATTERNS (each with statement, dimension, severity)
2. The EXISTING CONCEPTS before this run (each with label, framework, member patterns)
3. The FIXED FRAMEWORKS available: trunk_stability, kinetic_chain, footwork_positioning,
   contact_timing, serve_mechanics
4. The SYSTEM PROMPT that governed clustering
5. The SYSTEM'S OUTPUT: assign (pattern→existing concept) and new_concept

Evaluate:
- **Functional clustering**: Are patterns grouped by FUNCTIONAL ROLE / body mechanism, not by
  surface keyword? "Left shoulder used as stability anchor" and "left shoulder driving rotation"
  are DIFFERENT mechanisms (stability vs kinetic chain) despite both saying "shoulder". Two
  patterns about core engagement during movement belong together.
- **Framework correctness**: Is each concept docked to the right fixed framework? A shoulder
  stability concept belongs in trunk_stability, not kinetic_chain. A takeback/timing concept
  belongs in kinetic_chain.
- **Assign vs create**: Should any "new_concept" actually have been an assign to an existing
  concept? Should any "assign" have been a new concept?
- **Over-clustering / under-clustering**: Are mechanically distinct patterns forced into one
  concept? Are related patterns split across multiple concepts?

Return ONLY a JSON object (no prose, no code fences):
{
  "score": 0-100,
  "assignments": {
    "score": 0-100,
    "wrong": [{"pattern_id": 1, "concept_id": 2, "reason": "different mechanism roles"}],
    "should_be_new_concept": [{"pattern_id": 3, "reason": "no existing concept matches its role"}]
  },
  "new_concepts": {
    "score": 0-100,
    "framework_wrong": [{"concept_index": 0, "label": "x", "framework_used": "y", "framework_expected": "z"}],
    "over_clustered": [{"concept_index": 1, "distinct_mechanisms": ["A", "B"]}],
    "should_be_assign": [{"concept_index": 2, "existing_concept_id": 3}]
  },
  "overall_notes": "summary assessment"
}
```

- [ ] **Step 4: Create briefing judge prompt**

```jinja
{# backend/prompts/judge_briefing_system.jinja #}
You are a quality evaluator for a tennis coaching briefing system. Your job is to judge how
well the briefing uses the memory packet to give personalized, actionable advice.

You are given:
1. The MEMORY PACKET: dual-axis focus, framework landscape with trends, dimension scores with
   deltas, active patterns with severity, resolved wins, and relapsed regressions
2. The SYSTEM PROMPT that governed briefing generation
3. The BRIEFING TEXT (the system's output)

Evaluate:
- **Groundedness**: Every claim in the briefing must be traceable to the memory packet. Flag any
  invented facts, mechanisms, or advice not supported by the data. "Your serve needs work" when
  serve scores are high and there are no serve patterns is an invention.
- **Severity/health direction**: Higher severity = louder weakness (bad). Higher health/score =
  better. Does the briefing correctly treat severity as a problem signal and health/score as
  positive? A briefing that says "your shoulder stability pattern is strong (severity 0.8)" gets
  the direction wrong — high severity means it's a loud weakness.
- **Specificity**: Is the advice specific and actionable, or generic? "Focus on your serve" is
  weak; "Keep your left shoulder braced through the toss — it's been dropping and causing
  inconsistency" is strong. Judge whether the briefing is personalized vs boilerplate.
- **Structure**: Does it name 1-2 focus areas? Give a concrete adjustment? Point to a strength?
  Celebrate resolved wins? Flag relapses gently?
- **Thin-memory handling**: If memory is thin (few/no patterns, scores near 50), does the
  briefing stay appropriately general without inventing specifics? This is correct behavior.

Return ONLY a JSON object (no prose, no code fences):
{
  "score": 0-100,
  "groundedness": {
    "score": 0-100,
    "invented_claims": [{"claim": "...", "why_invented": "no supporting data in memory packet"}]
  },
  "direction_correctness": {
    "score": 0-100,
    "errors": [{"claim": "...", "error": "treats high severity as positive"}]
  },
  "specificity": {
    "score": 0-100,
    "generic_advice": ["..."],
    "specific_advice": ["..."]
  },
  "structure": {
    "score": 0-100,
    "has_focus": true,
    "has_concrete_adjustment": true,
    "has_strength": true,
    "has_celebration": false,
    "has_relapse_flag": false
  },
  "overall_notes": "summary assessment"
}
```

- [ ] **Step 5: Verify all prompts render without errors**

Run:
```bash
uv run python -c "
from app import qwen
# Render each judge prompt to verify it compiles
qwen.render_prompt('judge_extraction_system.jinja')
qwen.render_prompt('judge_pattern_system.jinja')
qwen.render_prompt('judge_concept_system.jinja')
qwen.render_prompt('judge_briefing_system.jinja')
print('PASS: all judge prompts render')
"
```
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add backend/prompts/judge_extraction_system.jinja \
        backend/prompts/judge_pattern_system.jinja \
        backend/prompts/judge_concept_system.jinja \
        backend/prompts/judge_briefing_system.jinja
git commit -m "feat(polish): judge prompts for all 4 memory tiers"
```

---

### Task 4: `judge` command — call stronger model to evaluate each tier

**Files:**
- Modify: `backend/scripts/polish.py`

**Interfaces:**
- Consumes: `read_snapshot`, `write_snapshot` from Task 1; judge prompts from Task 3
- Produces: `cmd_judge(args)` implementation, `_judge_extraction`, `_judge_patterns`, `_judge_concepts`, `_judge_briefing` helper functions

- [ ] **Step 1: Add judge command implementation to polish.py**

Replace the stub `cmd_judge` and add helper functions:

```python
def _call_judge(system_prompt: str, user_content: str, model: str) -> dict:
    """Call the judge model and parse its structured JSON output."""
    from app import qwen
    import re

    reply = qwen.chat(user_content, system=system_prompt, model=model)
    text = (reply or "").strip()
    # Strip fences if present
    fenced = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.DOTALL)
    if fenced:
        text = fenced.group(1)
    return json.loads(text)


def _judge_extraction(snapshot: dict, model: str) -> dict:
    """Judge extraction quality: evidence_type, specificity, coverage, precision."""
    from app import qwen
    judge_system = qwen.render_prompt("judge_extraction_system.jinja")
    extraction_system = qwen.render_prompt("extraction_system.jinja",
                                           strokes=list(__import__("app.models").models.STROKES))
    results = []
    for i, session in enumerate(snapshot):
        user = json.dumps({
            "session_note": session["note"],
            "system_prompt_used": extraction_system,
            "extracted_observations": session["observations"],
        }, indent=2, ensure_ascii=False)
        try:
            result = _call_judge(judge_system, user, model)
            result["session_index"] = i
            result["lesson"] = session.get("lesson", "?")
            results.append(result)
            print(f"  extraction judge: session {i} ({session.get('lesson', '?')}) score={result.get('score', '?')}")
        except Exception as e:
            print(f"  extraction judge: session {i} FAILED: {e}")
            results.append({"session_index": i, "lesson": session.get("lesson", "?"), "error": str(e)})
    return results


def _judge_patterns(snapshot: dict, model: str) -> list[dict]:
    """Judge pattern matching quality per consolidation run."""
    from app import qwen
    judge_system = qwen.render_prompt("judge_pattern_system.jinja")
    results = []
    for i, run in enumerate(snapshot):
        user = json.dumps({
            "system_prompt_used": run["system_prompt"],
            "new_observations": "see user_prompt for formatted observations",
            "existing_patterns": "see user_prompt for formatted patterns",
            "user_prompt_sent_to_model": run["user_prompt"],
            "model_output": {
                "matches": run["parsed_ops"]["matches"],
                "new_patterns": run["parsed_ops"]["new_patterns"],
            },
        }, indent=2, ensure_ascii=False)
        try:
            result = _call_judge(judge_system, user, model)
            result["run_index"] = i
            result["lesson"] = run.get("lesson", "?")
            results.append(result)
            print(f"  pattern judge: run {i} ({run.get('lesson', '?')}) score={result.get('score', '?')}")
        except Exception as e:
            print(f"  pattern judge: run {i} FAILED: {e}")
            results.append({"run_index": i, "lesson": run.get("lesson", "?"), "error": str(e)})
    return results


def _judge_concepts(snapshot: dict, model: str) -> dict:
    """Judge concept clustering quality."""
    from app import qwen
    judge_system = qwen.render_prompt("judge_concept_system.jinja")
    user = json.dumps({
        "system_prompt_used": snapshot["system_prompt"],
        "user_prompt_sent_to_model": snapshot["user_prompt"],
        "model_output": {
            "assign": snapshot["parsed_ops"]["assign"],
            "new_concept": snapshot["parsed_ops"]["new_concept"],
        },
    }, indent=2, ensure_ascii=False)
    try:
        result = _call_judge(judge_system, user, model)
        print(f"  concept judge: score={result.get('score', '?')}")
    except Exception as e:
        print(f"  concept judge: FAILED: {e}")
        result = {"error": str(e)}
    return result


def _judge_briefing(snapshot: dict, model: str) -> dict:
    """Judge briefing quality: groundedness, direction, specificity, structure."""
    from app import qwen
    judge_system = qwen.render_prompt("judge_briefing_system.jinja")
    if snapshot is None:
        return {"error": "no briefing snapshot"}
    user = json.dumps({
        "memory_packet": snapshot["context"],
        "system_prompt_used": snapshot["system_prompt"],
        "briefing_text": snapshot["content"],
    }, indent=2, ensure_ascii=False)
    try:
        result = _call_judge(judge_system, user, model)
        print(f"  briefing judge: score={result.get('score', '?')}")
    except Exception as e:
        print(f"  briefing judge: FAILED: {e}")
        result = {"error": str(e)}
    return result


def cmd_judge(args):
    """Judge one or all tiers of a snapshot with a stronger model."""
    aid = args.attempt_id
    model = args.judge_model
    tier = args.tier

    judge_results = {}

    if tier in ("extraction", "all"):
        obs = read_snapshot(aid, "01-observations")
        if obs:
            print(f"\n── JUDGING EXTRACTION ({len(obs)} sessions) with {model} ──")
            judge_results["extraction"] = _judge_extraction(obs, model)
        else:
            print("No observation snapshot found.")

    if tier in ("pattern", "all"):
        runs = read_snapshot(aid, "03-pattern-runs")
        if runs:
            print(f"\n── JUDGING PATTERN MATCHING ({len(runs)} runs) with {model} ──")
            judge_results["patterns"] = _judge_patterns(runs, model)
        else:
            print("No pattern-run snapshot found.")

    if tier in ("concept", "all"):
        cr = read_snapshot(aid, "05-concept-run")
        if cr:
            print(f"\n── JUDGING CONCEPT CLUSTERING with {model} ──")
            judge_results["concepts"] = _judge_concepts(cr, model)
        else:
            print("No concept-run snapshot found.")

    if tier in ("briefing", "all"):
        br = read_snapshot(aid, "07-briefing")
        if br:
            print(f"\n── JUDGING BRIEFING with {model} ──")
            judge_results["briefing"] = _judge_briefing(br, model)
        else:
            print("No briefing snapshot found.")

    write_snapshot(aid, "08-judge-results", {
        "judge_model": model,
        "tiers_judged": list(judge_results.keys()),
        "results": judge_results,
        "judged_at": str(__import__("datetime").datetime.now()),
    })
    print(f"\nJudge results saved to {snapshot_dir(aid) / '08-judge-results.json'}")
```

- [ ] **Step 2: Run a quick inspect + judge to verify end-to-end**

Run: `uv run python scripts/polish.py inspect --lessons 15,16 --fresh`

Then: `uv run python scripts/polish.py judge --attempt-id <aid-from-above> --judge-model qwen-max`

Expected: Judge scores printed per tier, results written to `08-judge-results.json`.

- [ ] **Step 3: Commit**

```bash
git add backend/scripts/polish.py
git commit -m "feat(polish): judge command — stronger-model evaluation per tier"
```

---

### Task 5: Mock gen prompts + `gen` command

**Files:**
- Create: `backend/prompts/mock_gen_system.jinja`
- Create: `backend/prompts/mock_gen_user.jinja`
- Modify: `backend/scripts/polish.py`

**Interfaces:**
- Produces: Mock generation prompt templates, `cmd_gen(args)` implementation

- [ ] **Step 1: Create mock generation system prompt**

```jinja
{# backend/prompts/mock_gen_system.jinja #}
You are a tennis player writing post-session coaching notes. Your persona and note-taking style
are described below. Generate realistic, varied session notes that a player of this type would
actually write.

Each session note should:
- Be 2-6 sentences/comments, matching the persona's verbosity
- Focus on technical mechanisms, body sensations, and specific corrections — not scores or
  generic "played well/badly"
- Include realistic tennis terminology for the skill level
- Show natural progression across sessions (some issues recur, some improve, new ones appear)
- Sometimes include emotional reactions, metaphors, or self-talk (match the persona style)
- For Chinese notes: use natural colloquial coaching language, mix of technical terms and body
  metaphors. For English notes: use the language style of the persona.

Return ONLY a JSON array (no prose, no code fences):
[
  {
    "lesson": <lesson number, starting from 1>,
    "played_at": "<YYYY-MM-DD date, following the cadence>",
    "note": "<the session note text>"
  }
]
```

- [ ] **Step 2: Create mock generation user prompt**

```jinja
{# backend/prompts/mock_gen_user.jinja #}
Generate {{ count }} session notes for a tennis player with the following persona:

**Skill level**: {{ persona }}
**Language**: {{ language }}
**Cadence**: {{ cadence }} sessions per week, starting from {{ start_date }}
**Focus areas**: {{ focus_areas }}

{% if persona_desc %}
**Persona description**: {{ persona_desc }}
{% endif %}

Generate sessions that span {{ weeks }} weeks. Include realistic patterns:
- Some issues appear early, get reinforced 3-4 times, then improve
- Some issues are fixed, then relapse once
- New issues appear mid-timeline
- At least 2-3 mechanisms persist across multiple sessions
- Vary session types: some explicit lessons, some self-practice, some match reflections
```

- [ ] **Step 3: Add gen command implementation to polish.py**

Replace the stub `cmd_gen`:

```python
PERSONAS = {
    "beginner-cn": {
        "skill": "beginner",
        "language": "Chinese only",
        "style": "simple observations, lots of fundamental issues, coach's instructions repeated verbatim, some frustration",
        "focus": "basic stroke mechanics, core stability, footwork fundamentals",
        "desc": "A beginner (~6 months) taking weekly lessons in China. Notes are simple: mostly repeating what the coach said, occasionally noting a new feeling. Struggles with consistency and often forgets fundamentals from lesson to lesson.",
    },
    "intermediate-en": {
        "skill": "intermediate",
        "language": "English only",
        "style": "reflective and analytical, tracks specific mechanisms, notes both problems and breakthroughs, uses technical terms",
        "focus": "kinetic chain sequencing, spin production, match tactics, serve consistency",
        "desc": "An intermediate club player (~3 years) who takes lessons bi-weekly and plays matches on weekends. Notes are thoughtful and self-analytical — tracks specific technique work across sessions, notices patterns, celebrates breakthroughs.",
    },
    "advanced-en": {
        "skill": "advanced",
        "language": "English only",
        "style": "terse and technical, coach-level vocabulary, focuses on subtle adjustments and match-play patterns",
        "focus": "shot selection, contact point micro-adjustments, serve variety, competition mental game",
        "desc": "An advanced tournament player (~10 years) working with a coach on fine-tuning. Notes are brief and specific — one or two key adjustments per session, using precise technical language. Focuses on competition performance and subtle mechanics.",
    },
    "intermediate-mixed": {
        "skill": "intermediate",
        "language": "mixed Chinese and English",
        "style": "switches between languages mid-note, uses English for technical terms and Chinese for feelings/metaphors",
        "focus": "all-court game, backhand development, serve mechanics, match composure",
        "desc": "A bilingual intermediate player taking lessons in China but consuming international tennis content. Notes mix languages freely — Chinese for body feel and metaphors, English for technical terms picked up from YouTube coaches.",
    },
    "minimalist-cn": {
        "skill": "intermediate",
        "language": "Chinese only",
        "style": "ultra-terse, bullet points only, 1-2 characters per point, no elaboration",
        "focus": "key reminders, no narrative",
        "desc": "An intermediate player who hates writing. Notes are extremely short: 3-5 bullet points of 2-6 characters each. No context, no narrative, just the bare mechanism cues.",
    },
}


def cmd_gen(args):
    """Generate mock session data for a specific persona."""
    from app import qwen, config

    persona_key = args.persona
    if persona_key not in PERSONAS:
        available = ", ".join(PERSONAS.keys())
        raise SystemExit(f"Unknown persona '{persona_key}'. Available: {available}")

    p = PERSONAS[persona_key]
    count = args.count
    cadence = args.cadence
    weeks = max(4, int(count / cadence))

    from datetime import date, timedelta
    start_date = date.today() - timedelta(weeks=weeks)

    system = qwen.render_prompt("mock_gen_system.jinja")
    user = qwen.render_prompt(
        "mock_gen_user.jinja",
        persona=p["skill"],
        language=p["language"],
        cadence=cadence,
        start_date=start_date.isoformat(),
        focus_areas=p["focus"],
        persona_desc=p["desc"],
        count=count,
        weeks=weeks,
    )

    print(f"Generating {count} sessions for persona '{persona_key}' ({p['skill']}, {p['language']})...")
    reply = qwen.chat(user, system=system, model=config.QWEN_CHAT_MODEL)
    text = (reply or "").strip()

    # Parse: strip fences, expect JSON array
    import re
    fenced = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.DOTALL)
    if fenced:
        text = fenced.group(1)
    try:
        sessions = json.loads(text)
    except json.JSONDecodeError as e:
        raise SystemExit(f"Mock generation returned invalid JSON: {e}\nRaw: {text[:500]}")

    if not isinstance(sessions, list):
        raise SystemExit(f"Expected JSON array, got {type(sessions).__name__}")

    # Validate and write
    out_dir = MOCK / persona_key
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / "sessions.jsonl"

    valid = 0
    with out_file.open("w") as f:
        for s in sessions:
            if not isinstance(s, dict) or "note" not in s:
                continue
            if "lesson" not in s:
                s["lesson"] = valid + 1
            if "played_at" not in s:
                # Generate dates following cadence
                days_offset = int(valid * (7 / cadence))
                s["played_at"] = (start_date + timedelta(days=days_offset)).isoformat()
            f.write(json.dumps(s, ensure_ascii=False) + "\n")
            valid += 1

    print(f"Generated {valid} sessions → {out_file}")
```

- [ ] **Step 4: Generate a small mock dataset and verify format**

Run: `uv run python scripts/polish.py gen --persona beginner-cn --count 3`

Expected: `data/mock/beginner-cn/sessions.jsonl` created with 3 entries in valid seed_sessions.jsonl format.

Verify:
```bash
uv run python -c "
import json
lines = open('data/mock/beginner-cn/sessions.jsonl').read().splitlines()
sessions = [json.loads(l) for l in lines if l.strip()]
assert len(sessions) == 3
for s in sessions:
    assert 'note' in s and len(s['note']) > 10
    assert 'played_at' in s
    assert 'lesson' in s
print(f'PASS: {len(sessions)} valid mock sessions')
"
```

- [ ] **Step 5: Run inspect on mock data to verify pipeline works**

Run: `uv run python scripts/polish.py inspect --mock-dir beginner-cn --fresh --limit 3`

Expected: 3 mock sessions ingested, patterns created, snapshots written.

- [ ] **Step 6: Commit**

```bash
git add backend/prompts/mock_gen_system.jinja backend/prompts/mock_gen_user.jinja backend/scripts/polish.py
git commit -m "feat(polish): mock data generator with 5 personas"
```

---

### Task 6: `diff` command — compare two snapshots

**Files:**
- Modify: `backend/scripts/polish.py`

**Interfaces:**
- Consumes: `read_snapshot` from Task 1
- Produces: `cmd_diff(args)` implementation

- [ ] **Step 1: Add diff command implementation**

Replace the stub `cmd_diff`:

```python
def _diff_observations(before: list, after: list) -> dict:
    """Diff observation snapshots: count changes, note differences per session."""
    changes = []
    for i, (b_sess, a_sess) in enumerate(zip(before, after)):
        b_obs = b_sess.get("observations", [])
        a_obs = a_sess.get("observations", [])
        if len(b_obs) != len(a_obs):
            changes.append({
                "session_index": i,
                "lesson": b_sess.get("lesson", "?"),
                "obs_before": len(b_obs),
                "obs_after": len(a_obs),
                "delta": len(a_obs) - len(b_obs),
            })
        # Compare evidence_types
        for j, (bo, ao) in enumerate(zip(b_obs, a_obs)):
            if bo.get("evidence_type") != ao.get("evidence_type"):
                changes.append({
                    "session_index": i, "lesson": b_sess.get("lesson", "?"),
                    "obs_index": j,
                    "field": "evidence_type",
                    "before": bo.get("evidence_type"),
                    "after": ao.get("evidence_type"),
                })
            if bo.get("recurrence_marker") != ao.get("recurrence_marker"):
                changes.append({
                    "session_index": i, "lesson": b_sess.get("lesson", "?"),
                    "obs_index": j,
                    "field": "recurrence_marker",
                    "before": bo.get("recurrence_marker"),
                    "after": ao.get("recurrence_marker"),
                })
    return {"type": "observations", "changes": changes}


def _diff_patterns(before: list, after: list) -> dict:
    """Diff pattern snapshots: count, severity, status changes."""
    b_map = {p["id"]: p for p in before}
    a_map = {p["id"]: p for p in after}

    new_ids = set(a_map) - set(b_map)
    removed_ids = set(b_map) - set(a_map)
    common_ids = set(b_map) & set(a_map)

    changes = []
    if new_ids:
        changes.append({"new_patterns": len(new_ids),
                        "details": [{"id": pid, "statement": a_map[pid]["statement"]} for pid in new_ids]})
    if removed_ids:
        changes.append({"removed_patterns": len(removed_ids),
                        "details": [{"id": pid, "statement": b_map[pid]["statement"]} for pid in removed_ids]})

    for pid in common_ids:
        bp, ap = b_map[pid], a_map[pid]
        field_changes = {}
        for field in ("severity", "status", "reinforced_count", "improvement_count",
                      "relapse_count", "last_change"):
            bv, av = bp.get(field), ap.get(field)
            if bv != av:
                field_changes[field] = {"before": bv, "after": av}
        if field_changes:
            changes.append({"pattern_id": pid, "statement": bp["statement"],
                            "changes": field_changes})

    return {"type": "patterns", "total_before": len(before), "total_after": len(after),
            "changes": changes}


def _diff_concepts(before: list, after: list) -> dict:
    """Diff concept snapshots: membership, severity, framework changes."""
    b_ids = {c["id"]: c for c in before}
    a_ids = {c["id"]: c for c in after}

    new_concepts = [c for c in after if c["id"] not in b_ids]
    changed = []
    for cid in set(b_ids) & set(a_ids):
        bc, ac = b_ids[cid], a_ids[cid]
        diffs = {}
        for field in ("severity", "valence_state", "last_change"):
            if bc.get(field) != ac.get(field):
                diffs[field] = {"before": bc.get(field), "after": ac.get(field)}
        b_members = {m["id"] for m in bc.get("members", [])}
        a_members = {m["id"] for m in ac.get("members", [])}
        if b_members != a_members:
            diffs["members"] = {"added": list(a_members - b_members),
                                "removed": list(b_members - a_members)}
        if diffs:
            changed.append({"concept_id": cid, "label": bc["label"], "changes": diffs})

    return {"type": "concepts", "new": [c["label"] for c in new_concepts],
            "changed": changed}


def _diff_scores(before: dict, after: dict) -> dict:
    """Diff score snapshots: dimension scores, overall, focus."""
    b_dims = {d["dimension"]: d["score"] for d in before.get("scores", {}).get("dimensions", [])}
    a_dims = {d["dimension"]: d["score"] for d in after.get("scores", {}).get("dimensions", [])}
    dim_changes = {}
    for dim in set(b_dims) | set(a_dims):
        delta = a_dims.get(dim, 0) - b_dims.get(dim, 0)
        if abs(delta) > 0.05:
            dim_changes[dim] = {"before": round(b_dims.get(dim, 0), 1),
                                "after": round(a_dims.get(dim, 0), 1),
                                "delta": round(delta, 1)}

    b_focus = before.get("focus", {})
    a_focus = after.get("focus", {})
    focus_changed = b_focus != a_focus

    return {"type": "scores",
            "overall_before": before.get("scores", {}).get("overall"),
            "overall_after": after.get("scores", {}).get("overall"),
            "dimension_changes": dim_changes,
            "focus_changed": focus_changed,
            "focus_before": b_focus, "focus_after": a_focus}


def _diff_briefing(before: dict, after: dict) -> dict:
    """Diff briefing: content length, judge scores if available."""
    b_content = before.get("content", "") if before else ""
    a_content = after.get("content", "") if after else ""
    return {"type": "briefing",
            "length_before": len(b_content), "length_after": len(a_content),
            "content_before": b_content, "content_after": a_content}


def cmd_diff(args):
    """Compare two snapshots and print a structured diff."""
    before_id, after_id = args.before, args.after
    tiers = {
        "observations": ("01-observations", _diff_observations),
        "patterns": ("02-patterns", _diff_patterns),
        "pattern_runs": ("03-pattern-runs", None),
        "concepts": ("04-concepts", _diff_concepts),
        "scores": ("06-scores", _diff_scores),
        "briefing": ("07-briefing", _diff_briefing),
    }

    print(f"── DIFF: {before_id} → {after_id} ──\n")
    for label, (filename, diff_fn) in tiers.items():
        b = read_snapshot(before_id, filename)
        a = read_snapshot(after_id, filename)
        if b is None and a is None:
            continue
        if b is None:
            print(f"[{label}] new (no baseline)")
        elif a is None:
            print(f"[{label}] removed (no post data)")
        elif diff_fn:
            result = diff_fn(b, a)
            changes = result.get("changes", [])
            if isinstance(changes, list) and not changes:
                print(f"[{label}] no changes")
            else:
                print(f"[{label}] {json.dumps(result, indent=2, ensure_ascii=False)}")
        else:
            print(f"[{label}] snapshot present (no structural diff)")
        print()
```

- [ ] **Step 2: Verify diff works with real snapshots**

Run: run inspect twice with same data, diff them:
```bash
uv run python scripts/polish.py inspect --lessons 15,16 --fresh --attempt-id diff-test-a
uv run python scripts/polish.py inspect --lessons 15,16 --fresh --attempt-id diff-test-b
uv run python scripts/polish.py diff diff-test-a diff-test-b
```
Expected: minor differences (LLM output varies), diff shows changes.

- [ ] **Step 3: Commit**

```bash
git add backend/scripts/polish.py
git commit -m "feat(polish): diff command — structured before/after comparison"
```

---

### Task 7: `report` command — markdown summary across all attempts

**Files:**
- Modify: `backend/scripts/polish.py`

**Interfaces:**
- Consumes: `SNAPSHOT`, `read_snapshot` from Task 1; all previous commands produce snapshots
- Produces: `cmd_report(args)` implementation

- [ ] **Step 1: Add report command implementation**

Replace the stub `cmd_report`:

```python
def cmd_report(args):
    """Generate a markdown report across all snapshot attempts."""
    if not SNAPSHOT.exists():
        raise SystemExit("No snapshots directory found. Run inspect first.")

    attempts = sorted(
        [d.name for d in SNAPSHOT.iterdir() if d.is_dir() and (d / "06-scores.json").exists()],
        key=lambda n: n,  # chronological by naming convention
    )
    if not attempts:
        raise SystemExit("No valid snapshots found (each needs at least 06-scores.json).")

    lines = [
        "# Polishing Report — Memory System Quality",
        "",
        f"Generated: {__import__('datetime').datetime.now().strftime('%Y-%m-%d %H:%M')}",
        f"Snapshots: {len(attempts)} attempts",
        "",
        "## Attempts",
        "",
    ]

    for aid in attempts:
        lines.append(f"### {aid}")
        # Judge results
        judge = read_snapshot(aid, "08-judge-results")
        if judge:
            lines.append(f"- **Judge model**: {judge.get('judge_model', '?')}")
            results = judge.get("results", {})
            for tier, data in results.items():
                if isinstance(data, list):
                    scores = [r.get("score", 0) for r in data if isinstance(r, dict) and "score" in r]
                    avg = round(sum(scores) / len(scores), 1) if scores else "N/A"
                    lines.append(f"- **{tier}** avg score: {avg} ({len(scores)} items)")
                elif isinstance(data, dict) and "score" in data:
                    lines.append(f"- **{tier}** score: {data['score']}")
        else:
            lines.append("- (not judged yet)")

        # Pattern stats
        patterns = read_snapshot(aid, "02-patterns")
        if patterns:
            active = [p for p in patterns if p.get("status") == "active"]
            resolved = [p for p in patterns if p.get("status") == "resolved"]
            lines.append(f"- **Patterns**: {len(patterns)} total ({len(active)} active, {len(resolved)} resolved)")
            lines.append(f"- **Avg severity** (active): {round(sum(p['severity'] for p in active) / len(active), 2) if active else 'N/A'}")

        # Score stats
        scores = read_snapshot(aid, "06-scores")
        if scores:
            sc = scores.get("scores", {})
            lines.append(f"- **Overall score**: {sc.get('overall', '?')}")
            focus = scores.get("focus", {})
            sf = focus.get("stroke", {})
            ff = focus.get("framework", {})
            if sf:
                lines.append(f"- **Stroke focus**: {sf.get('dimension', '?')} ({sf.get('score', '?')})")
            if ff:
                lines.append(f"- **Framework focus**: {ff.get('framework', '?')} (health {ff.get('health', '?')})")

        lines.append("")

    report = "\n".join(lines)

    if args.output:
        Path(args.output).write_text(report)
        print(f"Report written to {args.output}")
    else:
        print(report)
```

- [ ] **Step 2: Generate a test report**

Run: after having at least 2 snapshots:
```bash
uv run python scripts/polish.py report
```
Expected: Markdown output with attempt summaries, judge scores (if judged), pattern stats.

- [ ] **Step 3: Commit**

```bash
git add backend/scripts/polish.py
git commit -m "feat(polish): report command — markdown summary across all attempts"
```

---

### Task 8: Baseline run on curated seed data

**Files:**
- Modify: (none — this task uses the polish tool to produce snapshots and judge results)

**Interfaces:**
- Consumes: Full `polish.py` harness from Tasks 1-7, seed data from `data/seed_sessions.jsonl`
- Produces: `data/polish/snapshots/baseline/` with all 7 tier snapshots + judge results

- [ ] **Step 1: Run inspect on the curated 7-lesson arc**

This arc was defined in the memory core redesign: lessons 15, 16, 21, 46, 47, 58, 94 — it covers shoulder stability progression, a relapse at lesson 47, serve mechanics introduction, and overall arc.

```bash
uv run python scripts/polish.py inspect \
  --lessons 15,16,21,46,47,58,94 \
  --fresh \
  --attempt-id baseline
```

- [ ] **Step 2: Verify snapshot completeness**

```bash
ls data/polish/snapshots/baseline/
```
Expected: `01-observations.json`, `02-patterns.json`, `03-pattern-runs.json`, `04-concepts.json`, `05-concept-run.json`, `06-scores.json`, `07-briefing.json`.

- [ ] **Step 3: Run judge on all tiers**

```bash
uv run python scripts/polish.py judge --attempt-id baseline --judge-model qwen-max
```

- [ ] **Step 4: Read and document judge scores**

```bash
uv run python -c "
import sys; sys.path.insert(0,'.')
from scripts.polish import read_snapshot
import json
judge = read_snapshot('baseline', '08-judge-results')
results = judge['results']
# Print scores per tier
for tier, data in results.items():
    if isinstance(data, list):
        scores = [r.get('score', 0) for r in data if 'score' in r]
        avg = sum(scores)/len(scores) if scores else 0
        print(f'{tier}: avg={avg:.1f} ({len(scores)} items)')
    elif isinstance(data, dict):
        print(f'{tier}: score={data.get(\"score\", \"?\")}')
# Print high-severity issues
for tier, data in results.items():
    issues = []
    if isinstance(data, list):
        for r in data:
            for iss in r.get('issues', []):
                if iss.get('severity') == 'high':
                    issues.append(iss['description'])
    elif isinstance(data, dict):
        for iss in data.get('issues', []):
            if iss.get('severity') == 'high':
                issues.append(iss['description'])
    if issues:
        print(f'\nHIGH-SEVERITY ISSUES in {tier}:')
        for iss in issues:
            print(f'  - {iss}')
"
```

- [ ] **Step 5: Document findings**

Record the baseline scores and high-severity issues. This becomes the "before" in the fix pass.

Run: `uv run python scripts/polish.py report`
Capture the baseline report content.

- [ ] **Step 6: Commit snapshots reference (not the snapshots themselves)**

```bash
# Add .gitkeep to track the directory structure
mkdir -p data/polish/snapshots
touch data/polish/snapshots/.gitkeep
git add data/polish/snapshots/.gitkeep
git commit -m "chore: track polish snapshot directory"
```

---

### Task 9: Fix pass — systematic fixes with before/after evidence

**Files:**
- Modify: Various (prompts, config, consolidate.py) — each fix is isolated
- Reference: `data/polish/snapshots/baseline/` (before), `data/polish/snapshots/<fix-name>/` (after)

**Interfaces:**
- Consumes: Baseline judge results, full codebase access
- Produces: Fix snapshots + final report

**Process:** For each issue category found in Task 8, apply one isolated fix, re-inspect, re-judge, diff against baseline. If score improves, keep the fix. If it regresses, revert and document why.

The fix loop for each issue:

```
1. Identify: read baseline judge results → pick one high-severity issue
2. Hypothesize: what's the likely cause? (prompt? model? state machine? config?)
3. Fix: one isolated change
4. Verify: inspect --lessons 15,16,21,46,47,58,94 --fresh --attempt-id <fix-name>
5. Judge: judge --attempt-id <fix-name> --judge-model qwen-max
6. Diff: diff baseline <fix-name>
7. Decide: keep, revert, or iterate
```

- [ ] **Step 1: Fix extraction issues (if any)**

Based on judge results for extraction tier. Common fixes:
- Prompt: clarify evidence_type rules (Chinese cue words: "注意"/"要" → reminder, "问题"/"坏毛病"/"散" → issue, "好了"/"找到" → improvement)
- Model: try `qwen-max` for extraction instead of `qwen-plus`
- Config: no extraction config changes expected

- [ ] **Step 2: Fix pattern matching issues (if any)**

Based on judge results for pattern matching tier. Common fixes:
- Prompt: strengthen narrowness requirement, add examples of good/bad patterns
- Prompt: add instruction about near-duplicate avoidance
- Model: try `qwen-max` for pattern consolidation
- State machine: adjust `NEW_PATTERN_SEVERITY` if new patterns start too high/low

- [ ] **Step 3: Fix concept clustering issues (if any)**

Based on judge results for concept tier. Common fixes:
- Prompt: strengthen functional-role clustering instruction
- Config: adjust `CONCEPT_NEW_MIN_MEMBERS` if concepts are too fragmented
- State machine: adjust `CONCEPT_CADENCE_N` if slow loop runs too often/rarely

- [ ] **Step 4: Fix briefing issues (if any)**

Based on judge results for briefing tier. Common fixes:
- Prompt: tighten groundedness rules, clarify severity direction
- Context: adjust `BRIEFING_TOP_PATTERNS`, change what goes into the packet

- [ ] **Step 5: Cross-cutting fixes**

If a specific model tier consistently scores low:
- Upgrade that tier's model from `qwen-plus` to `qwen-max`
- Document the cost-quality tradeoff

If state machine behavior is off:
- Tune `DECAY_FACTOR`, `STRENGTHEN_BOOST`, `FADE_FLOOR`
- Tune resolve gates (`RESOLVE_IMPROVEMENTS_K`, `RESOLVE_SILENT_RUNS_S`)
- Tune `REMINDER_ONLY_DECAY_M`

- [ ] **Step 6: Run mock data generalization check**

For each mock persona generated in Task 5:
```bash
uv run python scripts/polish.py inspect --mock-dir <persona> --fresh --attempt-id mock-<persona>
uv run python scripts/polish.py judge --attempt-id mock-<persona> --judge-model qwen-max
```

Document any persona where scores significantly degrade.

- [ ] **Step 7: Generate final report**

```bash
uv run python scripts/polish.py report --output data/polish/final-report.md
```

- [ ] **Step 8: Commit all fix changes**

Each fix should be its own commit with before/after scores in the commit message.

```bash
git add <changed files>
git commit -m "fix(polish): <description> — judge score <tier>: <before> → <after>"
```