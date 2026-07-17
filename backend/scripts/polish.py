"""Polish harness — evaluate, analyze, and improve the three-tier memory pipeline.

Usage (run from backend/):
    uv run python scripts/polish.py inspect --lessons 15,16,47 --fresh
    uv run python scripts/polish.py inspect --video-files data/tennis_demo.MOV --vl-model qwen3-vl-plus --fresh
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
    pi.add_argument("--pattern-model", default=None, help="Override model for pattern consolidation (default: QWEN_CHAT_MODEL)")
    pi.add_argument("--concept-model", default=None, help="Override model for concept clustering (default: QWEN_CHAT_MODEL)")
    # Video-specific flags
    pi.add_argument("--video-files", help="Comma-separated paths to video files (local .mp4/.mov etc.)")
    pi.add_argument("--video-dir", help="Directory of video files to process")
    pi.add_argument("--vl-model", default=None, help="Override VL model for video extraction (default: QWEN_VL_MODEL)")
    pi.add_argument("--vl-fps", type=float, default=None, help="Override FPS for video sampling (default: QWEN_VL_FPS)")

    # judge
    pj = sub.add_parser("judge", help="Judge a snapshot with a stronger model")
    pj.add_argument("--attempt-id", required=True)
    pj.add_argument("--judge-model", default="qwen-max")
    pj.add_argument("--multimodal-judge", action="store_true",
                    help="Deprecated: video snapshots always use multimodal judge now")
    pj.add_argument("--multimodal-judge-model", default=None,
                    help="VL model for multimodal judging (default: QWEN_VL_JUDGE_MODEL)")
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


def _select_video_sessions(video_files: str | None, video_dir: str | None) -> list[dict]:
    """Scan video files, upload each to OSS, return list of {path, url, basename} dicts."""
    from app import ingest

    paths: list[Path] = []
    if video_files:
        for p in video_files.split(","):
            p = p.strip()
            if p:
                paths.append(Path(p))
    if video_dir:
        d = Path(video_dir)
        if not d.is_dir():
            raise SystemExit(f"video-dir not found: {d}")
        exts = {".mp4", ".mov", ".m4v", ".webm"}
        paths.extend(sorted(p for p in d.iterdir() if p.suffix.lower() in exts))

    if not paths:
        raise SystemExit("no video files found (--video-files or --video-dir)")

    rows = []
    for p in paths:
        if not p.exists():
            print(f"  SKIP: file not found: {p}")
            continue
        data = p.read_bytes()
        try:
            url = ingest.upload_clip(data, p.name)
        except Exception as e:
            print(f"  SKIP: upload failed for {p.name}: {e}")
            continue
        rows.append({"path": str(p), "url": url, "basename": p.name, "lesson": p.stem})
        print(f"  uploaded: {p.name} → {url[:60]}...")

    if not rows:
        raise SystemExit("no video files successfully uploaded")
    return rows


def _is_video_snapshot(sessions: list[dict]) -> bool:
    """Detect video source: source_ref values are timecodes like '00:03-00:09'."""
    import re

    tc = re.compile(r"^\d{2}:\d{2}-\d{2}:\d{2}$")
    for s in sessions:
        for o in s.get("observations", []):
            ref = o.get("source_ref", "")
            if isinstance(ref, str) and tc.match(ref):
                return True
    return False


def _wipe_db(conn) -> None:
    """Clear and re-initialize the DB."""
    from app import config, db as dbm
    conn.execute("PRAGMA foreign_keys=OFF")
    for (t,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
        conn.execute(f"DELETE FROM {t}")
    try:
        conn.execute("DELETE FROM sqlite_sequence")
    except sqlite3.OperationalError:
        pass  # no AUTOINCREMENT columns → sqlite_sequence doesn't exist
    conn.commit()
    conn.execute("PRAGMA foreign_keys=ON")
    dbm.init_db(config.DEV_USER_ID)


def _attempt_id(args) -> str:
    if args.attempt_id:
        return args.attempt_id
    ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    if getattr(args, "video_files", None) or getattr(args, "video_dir", None):
        return f"video-{ts}"
    src = "mock" if getattr(args, "mock_dir", None) else "seed"
    return f"{src}-{ts}"


# ── Command handlers ────────────────────────────────────────────────────────


def cmd_inspect(args):
    """Run the full pipeline and snapshot every intermediate result."""
    from app import qwen, config
    from app import db as dbm
    from app.agent import MemoryAgent
    from app.ingest import parse_observations, extract_video
    from app.models import STROKES, FRAMEWORKS
    from app.consolidate import Consolidator

    is_video = bool(getattr(args, "video_files", None) or getattr(args, "video_dir", None))

    if is_video:
        rows = _select_video_sessions(
            getattr(args, "video_files", None),
            getattr(args, "video_dir", None),
        )
    else:
        rows = _select_sessions(
            getattr(args, "lessons", None),
            getattr(args, "mock_dir", None),
            getattr(args, "start", 0),
            getattr(args, "limit", None),
        )
    if not rows:
        raise SystemExit("no matching sessions found")

    dbm.init_db(config.DEV_USER_ID)
    conn = dbm.connect(config.DEV_USER_ID)
    agent = MemoryAgent(conn, config.DEV_USER_ID)
    aid = _attempt_id(args)

    if args.fresh:
        _wipe_db(conn)
        print(f"DB wiped (--fresh). Attempt: {aid}")

    # --- Per-session pipeline ---
    all_observations = []  # across all sessions, for snapshot
    pattern_runs = []      # per-run ops + prompts

    vl_model = getattr(args, "vl_model", None) or config.QWEN_VL_MODEL
    vl_fps = getattr(args, "vl_fps", None) or config.QWEN_VL_FPS
    source_label = "VIDEO" if is_video else "TEXT"

    print(f"\n── {source_label} INGEST + FAST LOOP ({len(rows)} sessions) ──")
    for r in rows:
        if is_video:
            # Video extraction
            video_url = r["url"]
            extraction_system = qwen.render_prompt("video_extraction_system.jinja", strokes=list(STROKES))
            extraction_user = qwen.render_prompt("video_extraction_user.jinja")
            reply = qwen.vl_chat(
                extraction_user, video_url,
                system=extraction_system, model=vl_model, fps=vl_fps,
            )
            observations = parse_observations(reply)
            lesson = r["basename"]
            played_at = ""
            note = ""

            # Log session with pre-extracted observations (no double-extract)
            sid = agent.episodes.log_session_manual(
                source="video", observations=observations, model=vl_model,
                played_at=played_at, raw_note="", media_ref=video_url,
            )
        else:
            # Text extraction
            note = r.get("note", "")
            lesson = r.get("lesson", r.get("session", "?"))
            played_at = r.get("played_at", "")

            extraction_system = qwen.render_prompt("extraction_system.jinja", strokes=list(STROKES))
            extraction_user = qwen.render_prompt("extraction_user.jinja", note=note)
            reply = qwen.chat(extraction_user, system=extraction_system, model=config.QWEN_CHAT_MODEL)
            observations = parse_observations(reply)

            # Log session
            sid = agent.episodes.log_session(note, played_at)

        conn.commit()

        n_obs = len(observations)
        all_observations.append({
            "session_id": sid, "lesson": lesson, "played_at": played_at,
            "note": note if not is_video else f"[video: {r['basename']}]",
            "observations": [o.model_dump() for o in observations],
            "extraction_system": extraction_system,
            "extraction_user": extraction_user,
            "extraction_model": vl_model if is_video else config.QWEN_CHAT_MODEL,
            "extraction_raw_reply": reply,
            "video_url": r.get("url") if is_video else None,
        })

        # Fast loop: pattern consolidation
        pattern_system = qwen.render_prompt("pattern_system.jinja")
        # Re-run propose_ops manually to capture the exact prompt + reply
        consolidator = Consolidator(conn)
        obs_for_llm = consolidator._load_observations([sid])
        pats_for_llm = consolidator._load_patterns()
        pattern_user = qwen.render_prompt("pattern_user.jinja",
                                          observations=obs_for_llm, patterns=pats_for_llm)
        pattern_model = getattr(args, "pattern_model", None) or config.QWEN_CHAT_MODEL
        pattern_reply = qwen.chat(pattern_user, system=pattern_system, model=pattern_model)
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
    concept_model = getattr(args, "concept_model", None) or config.QWEN_CHAT_MODEL
    concept_reply = qwen.chat(concept_user, system=concept_system, model=concept_model)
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
        ctx = agent.briefing_context()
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
    scores = agent.get_scores()
    focus = agent.get_focus()
    frameworks = agent.framework_health()
    all_patterns = agent.list_patterns(include_faded=True)
    all_concepts = agent.list_concepts()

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


def _judge_video_extraction_multimodal(snapshot: dict, judge_model: str) -> dict:
    """Judge video extraction with a multimodal model that WATCHES THE VIDEO.

    Unlike the text-only judge, this sends the video clip to the judge model so it
    can verify each observation against what it actually sees. Uses qwen.vl_chat
    to deliver the video + extraction results together.
    """
    from app import qwen, config
    import re

    judge_system = qwen.render_prompt("judge_video_extraction_multimodal_system.jinja")
    results = []
    for i, session in enumerate(snapshot):
        video_url = session.get("video_url")
        if not video_url:
            print(f"  multimodal judge: session {i} SKIP — no video_url in snapshot")
            results.append({"session_index": i, "error": "no video_url in snapshot"})
            continue

        # Build the user content: the extraction results as text
        extraction_text = json.dumps({
            "extracted_observations": session["observations"],
        }, indent=2, ensure_ascii=False)

        try:
            reply = qwen.vl_chat(
                extraction_text, video_url,
                system=judge_system, model=judge_model, fps=1.0,
            )
            text = (reply or "").strip()
            fenced = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.DOTALL)
            if fenced:
                text = fenced.group(1)
            result = json.loads(text)
            result["session_index"] = i
            result["lesson"] = session.get("lesson", "?")
            results.append(result)
            prec = result.get("precision", {})
            over = result.get("over_observation", {})
            print(f"  multimodal judge: session {i} ({session.get('lesson', '?')}) "
                  f"score={result.get('score', '?')} precision={prec.get('score', '?')} "
                  f"invented={prec.get('invented_count', '?')}/{over.get('count', '?')}")
        except Exception as e:
            print(f"  multimodal judge: session {i} FAILED: {e}")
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
    from app import config

    aid = args.attempt_id
    model = args.judge_model
    tier = args.tier

    judge_results = {}
    judge_models = {}  # actual model used per tier

    if tier in ("extraction", "all"):
        obs = read_snapshot(aid, "01-observations")
        if obs:
            if _is_video_snapshot(obs):
                used_model = getattr(args, "multimodal_judge_model", None) or config.QWEN_VL_JUDGE_MODEL
                print(f"\n── JUDGING VIDEO EXTRACTION (multimodal, {len(obs)} sessions) with {used_model} ──")
                judge_results["extraction"] = _judge_video_extraction_multimodal(obs, used_model)
            else:
                used_model = model
                print(f"\n── JUDGING EXTRACTION ({len(obs)} sessions) with {used_model} ──")
                judge_results["extraction"] = _judge_extraction(obs, used_model)
            judge_models["extraction"] = used_model
        else:
            print("No observation snapshot found.")

    if tier in ("pattern", "all"):
        runs = read_snapshot(aid, "03-pattern-runs")
        if runs:
            print(f"\n── JUDGING PATTERN MATCHING ({len(runs)} runs) with {model} ──")
            judge_results["patterns"] = _judge_patterns(runs, model)
            judge_models["patterns"] = model
        else:
            print("No pattern-run snapshot found.")

    if tier in ("concept", "all"):
        cr = read_snapshot(aid, "05-concept-run")
        if cr:
            print(f"\n── JUDGING CONCEPT CLUSTERING with {model} ──")
            judge_results["concepts"] = _judge_concepts(cr, model)
            judge_models["concepts"] = model
        else:
            print("No concept-run snapshot found.")

    if tier in ("briefing", "all"):
        br = read_snapshot(aid, "07-briefing")
        if br:
            print(f"\n── JUDGING BRIEFING with {model} ──")
            judge_results["briefing"] = _judge_briefing(br, model)
            judge_models["briefing"] = model
        else:
            print("No briefing snapshot found.")

    write_snapshot(aid, "08-judge-results", {
        "judge_models": judge_models,
        "tiers_judged": list(judge_results.keys()),
        "results": judge_results,
        "judged_at": str(__import__("datetime").datetime.now()),
    })
    print(f"\nJudge results saved to {snapshot_dir(aid) / '08-judge-results.json'}")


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


# ── Diff helpers ──────────────────────────────────────────────────────────────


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
            # Determine if the result reports any meaningful changes.
            # Different diff functions use different keys: "changes", "new"/"changed",
            # "dimension_changes", "focus_changed", or content keys for briefing.
            meaningful_keys = set(result.keys()) - {"type", "total_before", "total_after"}
            has_changes = bool(meaningful_keys) and not (
                # An empty "changes" list with no other keys means no changes.
                result.get("changes") == [] and
                not result.get("new") and
                not result.get("changed") and
                not result.get("dimension_changes")
            )
            if has_changes:
                print(f"[{label}] {json.dumps(result, indent=2, ensure_ascii=False)}")
            else:
                print(f"[{label}] no changes")
        else:
            print(f"[{label}] snapshot present (no structural diff)")
        print()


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


if __name__ == "__main__":
    main()