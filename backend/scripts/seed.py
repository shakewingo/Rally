"""Seed Rally with the real coaching-note corpus via the live ingestion API.

Replays data/seed_sessions.jsonl through POST /api/sessions in chronological
order, so episodic writes (and later consolidation) happen exactly as they
would in real use — no shortcuts into the DB.

Usage:
    python scripts/seed.py                          # all sessions -> localhost:8000
    python scripts/seed.py --limit 5                # first 5 only (cheap test)
    python scripts/seed.py --base-url http://8.149.134.170  # seed the ECS deploy
    python scripts/seed.py --lessons 15,31,44,55,70,88 --consolidate   # curated demo: evolving memory
    python scripts/seed.py --consolidate                               # full corpus through the loop

Each session is one Qwen extraction call; --consolidate adds one consolidation
call per session. The full 67-session corpus costs roughly 67 calls (134 with
--consolidate) — run --limit or --lessons first when testing changes.
"""

import argparse
import json
import time
import urllib.request
from pathlib import Path

SEED = Path(__file__).resolve().parent.parent.parent / "data" / "seed_sessions.jsonl"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--start", type=int, default=0, help="skip the first N sessions (resume)")
    parser.add_argument("--consolidate", action="store_true",
                        help="run POST /api/consolidate after each session (evolve memory incrementally)")
    parser.add_argument("--lessons", type=str, default=None,
                        help="comma-separated lesson numbers to replay (curated demo subset)")
    args = parser.parse_args()

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    rows = [json.loads(line) for line in SEED.read_text().splitlines() if line.strip()]
    if args.lessons:
        wanted = {int(x) for x in args.lessons.split(",") if x.strip()}
        rows = [r for r in rows if r["lesson"] in wanted]
    rows = rows[args.start : (args.start + args.limit) if args.limit else None]

    ok = failed = 0
    for i, row in enumerate(rows):
        req = urllib.request.Request(
            f"{args.base_url}/api/sessions",
            data=json.dumps({"note": row["note"], "played_at": row["played_at"]}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        t0 = time.monotonic()
        try:
            with opener.open(req, timeout=120) as resp:
                body = json.loads(resp.read())
            status, n_obs = body["status"], len(body["observations"])
        except Exception as e:
            status, n_obs = f"request error: {e}", 0
        ok += status == "ingested"
        failed += status != "ingested"
        print(
            f"[{args.start + i + 1}/{args.start + len(rows)}] lesson {row['lesson']} "
            f"({row['played_at']}) -> {status}, {n_obs} obs, {time.monotonic() - t0:.1f}s"
        )
        if args.consolidate:
            creq = urllib.request.Request(f"{args.base_url}/api/consolidate", data=b"", method="POST")
            try:
                with opener.open(creq, timeout=120) as cresp:
                    diff = json.loads(cresp.read())["diff"]
                print(f"      consolidated: {diff['new']} new · {diff['reinforced']} reinforced · "
                      f"{diff['faded']} fading · {diff['resolved']} resolved")
            except Exception as e:
                print(f"      consolidate error: {e}")
    print(f"done: {ok} ingested, {failed} failed (raw kept for retry)")


if __name__ == "__main__":
    main()
