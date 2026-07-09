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
import sqlite3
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


# ── Helpers ──────────────────────────────────────────────────────────────────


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
    try:
        conn.execute("DELETE FROM sqlite_sequence")
    except sqlite3.OperationalError:
        pass  # no AUTOINCREMENT columns → sqlite_sequence doesn't exist
    conn.commit()
    conn.execute("PRAGMA foreign_keys=ON")
    dbm.init_db()


def _attempt_id(args) -> str:
    if args.attempt_id:
        return args.attempt_id
    ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    src = "mock" if getattr(args, "mock_dir", None) else "seed"
    return f"{src}-{ts}"


# ── Command handlers ────────────────────────────────────────────────────────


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


def cmd_gen(args): pass
def cmd_diff(args): pass
def cmd_report(args): pass


if __name__ == "__main__":
    main()