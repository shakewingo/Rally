"""Build seed_sessions.jsonl from the raw coaching notes in demo.text.

Cleaning rules:
- Every `第N节` (or dated `王丹第N节课`) header starts a session; the note body is
  kept verbatim (episodic truth) minus the date/header bookkeeping lines.
- Original dates are sparse and span a school-year with gaps, so played_at is
  mocked as a steady ~2 lessons/week cadence anchored so the last lesson lands
  just before "today" — giving the memory system a realistic long arc.
- Duplicate/decreasing lesson numbers (e.g. 第42节 twice) get bumped to keep
  the sequence monotonic; the trailing undated note becomes the final session.

Run:  python data/build_seed.py   (writes data/seed_sessions.jsonl)
"""

import json
import re
from datetime import date, timedelta
from pathlib import Path

RAW = Path(__file__).parent / "demo.text"
OUT = Path(__file__).parent / "seed_sessions.jsonl"

ANCHOR_LESSON = 94          # last numbered lesson...
ANCHOR_DATE = date(2026, 7, 1)   # ...played_at this date
CADENCE_DAYS = 3.5          # ~2 lessons/week

HEADER = re.compile(r"^(?:王丹)?第\s*(\d+)\s*节(?:课)?$")
DATE_LINE = re.compile(r"^[\d/\-. ]+$")


def parse(raw: str) -> list[dict]:
    sessions: list[dict] = []
    current: dict | None = None
    for line in raw.splitlines():
        line = line.strip()
        if DATE_LINE.match(line):
            continue  # sparse original dates are replaced by the mocked cadence
        m = HEADER.match(line)
        if m:
            current = {"lesson": int(m.group(1)), "lines": []}
            sessions.append(current)
            continue
        if line and current is None:  # trailing block without a header (slice tips)
            current = {"lesson": None, "lines": []}
            sessions.append(current)
        if current is not None and line:
            current["lines"].append(line)
    return sessions


def main() -> None:
    sessions = parse(RAW.read_text())

    # Monotonic lesson numbers: bump duplicates, tail note = last + 1.
    last = 0
    for s in sessions:
        n = s["lesson"] if s["lesson"] and s["lesson"] > last else last + 1
        s["lesson"] = n
        last = n

    with OUT.open("w") as f:
        for s in sessions:
            played = ANCHOR_DATE + timedelta(days=round((s["lesson"] - ANCHOR_LESSON) * CADENCE_DAYS))
            f.write(
                json.dumps(
                    {
                        "lesson": s["lesson"],
                        "played_at": played.isoformat(),
                        "note": "\n".join(s["lines"]),
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
    print(f"{len(sessions)} sessions -> {OUT}")
    first, last_s = sessions[0], sessions[-1]
    print(f"lesson {first['lesson']} .. {last_s['lesson']}")


if __name__ == "__main__":
    main()
