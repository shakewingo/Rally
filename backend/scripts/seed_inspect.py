"""Seed selected coaching notes through the memory pipeline and inspect the DB.

A hands-on test harness for consolidation quality: it drives the pipeline DIRECTLY via
`MemoryAgent` (extraction -> run_pattern per session -> run_concepts -> briefing), then
prints the resulting backend state straight from the DB — the Scout Report (patterns), the
framework -> concept tree, dimension scores/focus, and the briefing. You pick which samples
to seed; you see exactly what the memory became.

Samples come from data/seed_sessions.jsonl (lessons 15-94). Uses live Qwen: one extraction
and one consolidation call per session, one concept-clustering call, one briefing call.

Usage (run from backend/):
    uv run python scripts/seed_inspect.py --lessons 15,16,21,46,47,58,94   # a curated arc
    uv run python scripts/seed_inspect.py --limit 5 --fresh                # first 5, wipe DB first
    uv run python scripts/seed_inspect.py --lessons 15,47 --no-brief       # skip the briefing call
    uv run python scripts/seed_inspect.py --limit 3 --fresh --clear-after  # test, then leave DB empty
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # make `app` importable

from app import db  # noqa: E402
from app.agent import MemoryAgent  # noqa: E402
from app import config  # noqa: E402

SEED = Path(__file__).resolve().parent.parent.parent / "data" / "seed_sessions.jsonl"


def select(rows: list[dict], lessons: str | None, start: int, limit: int | None) -> list[dict]:
    """Pick which corpus rows to seed: by lesson number, then a start/limit window."""
    if lessons:
        wanted = {int(x) for x in lessons.split(",") if x.strip()}
        rows = [r for r in rows if r["lesson"] in wanted]
    return rows[start : (start + limit) if limit else None]


def wipe(conn) -> None:
    """Clear all content from the DB, then re-seed the fixed rows (dimension_scores + cursors)."""
    conn.execute("PRAGMA foreign_keys=OFF")
    for (t,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
        conn.execute(f"DELETE FROM {t}")
    conn.execute("DELETE FROM sqlite_sequence")  # reset AUTOINCREMENT counters
    conn.commit()
    conn.execute("PRAGMA foreign_keys=ON")
    db.init_db(config.DEV_USER_ID)  # re-seed the six dimension_scores + meta cursors


def report(agent: MemoryAgent) -> None:
    """Print the derived memory state straight from the DB."""
    print("\n── SCOUT REPORT (patterns, incl. faded) ──")
    for p in agent.list_patterns(include_faded=True):
        print(f"  [{p['tag']:11}] {p['dimension']:11} s={p['severity']:.2f} seen={p['seen']} "
              f"relapse={p['relapse_count']} :: {p['statement']}")

    print("\n── FRAMEWORK TREE (concepts) ──")
    for c in agent.list_concepts():
        print(f"  [{c['framework']:20}] {c['label']:26} s={c['severity']:.2f} {c['valence_state']}")
        for m in c["members"]:
            print(f"        - ({m['dimension']}) {m['statement']}")

    sc = agent.get_scores()
    focus = agent.get_focus()
    print(f"\n── SCORES ──  overall={sc['overall']}  streak={agent.episodes.week_streak()}")
    print(f"── FOCUS ──  stroke={focus['stroke']}  framework={focus['framework']}")
    for d in sc["dimensions"]:
        print(f"    {d['dimension']:11} {d['score']:.1f} (Δ{d['delta']:+.1f})")


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--lessons", help="comma-separated lesson numbers to seed (e.g. 15,16,47)")
    ap.add_argument("--limit", type=int, default=None, help="seed only the first N selected")
    ap.add_argument("--start", type=int, default=0, help="skip the first N selected (resume)")
    ap.add_argument("--fresh", action="store_true", help="wipe the DB BEFORE seeding")
    ap.add_argument("--clear-after", action="store_true", help="wipe the DB AFTER inspecting")
    ap.add_argument("--no-brief", action="store_true", help="skip the (live) briefing call")
    args = ap.parse_args()

    rows = select(
        [json.loads(line) for line in SEED.read_text().splitlines() if line.strip()],
        args.lessons, args.start, args.limit,
    )
    if not rows:
        print("no matching samples in seed_sessions.jsonl")
        return

    db.init_db(config.DEV_USER_ID)
    conn = db.connect(config.DEV_USER_ID)
    agent = MemoryAgent(conn, config.DEV_USER_ID)
    if args.fresh:
        wipe(conn)
        print("DB wiped (--fresh).")

    print(f"\n── INGEST + FAST CONSOLIDATION ({len(rows)} sessions) ──")
    for r in rows:
        sid = agent.episodes.log_session(r["note"], r["played_at"])
        conn.commit()
        n_obs = conn.execute(
            "SELECT COUNT(*) FROM observations WHERE session_id=?", (sid,)
        ).fetchone()[0]
        diff = agent.consolidator.run_pattern()["diff"]
        conn.commit()
        nz = {str(k): v for k, v in diff.items() if v}
        print(f"  lesson {r['lesson']:>2} ({r['played_at']}) s{sid} → {n_obs} obs; {nz or 'no change'}")

    print("\n── SLOW LOOP (concept clustering) ──")
    print("  ", agent.consolidator.run_concepts()["diff"])
    conn.commit()

    report(agent)

    if not args.no_brief:
        print("\n── BRIEFING ──")
        print(" ", agent.brief()["content"])
        conn.commit()

    if args.clear_after:
        wipe(conn)
        print("\nDB cleared (--clear-after).")
    conn.close()


if __name__ == "__main__":
    main()
