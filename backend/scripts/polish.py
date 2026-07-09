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