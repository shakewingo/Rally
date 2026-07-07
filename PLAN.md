# Rally — AI Tennis Memory Coach

> Working name; the product is a memory-first AI coach that accumulates a model of *your*
> tennis game across sessions and gets sharper every time you play.

**Hackathon:** Qwen Cloud Global AI Hackathon · **Track:** MemoryAgent · **Team:** solo
**Build ends:** Jul 8, 2026 · **Submit:** Jul 9, 2026 · **Today:** Jul 2, 2026 · 
**Official website:** https://www.qwencloud.com/challenge/hackathon

---

## 1. Thesis

A real coach is valuable because they *remember your last lesson*. You don't, and no app does
either — you play, forget what you were working on, and never see the arc of your progress.

Rally is an agent whose entire job is to remember. After each session you drop a note (text
now, video later). The agent extracts structured observations, consolidates them into an
evolving model of your game, lets old noise fade, and — before your next session — briefs you
with advice no generic coach could give. The demo money-shot: **session 1 gives generic tips;
session 8 says something specific and personal.**

Everything else (dimension scores, streaks, dashboard) is *derived from the memory*, not
entered by hand. The dashboard is a window into memory state, not a separate feature.

## 2. Why this wins on the rubric

| Criterion | Weight | How Rally scores |
|---|---|---|
| Innovation & AI creativity | 30% | Three-tier memory with a consolidation + decay loop; multimodal ingestion (Qwen-VL) feeding one schema |
| Technical depth & engineering | 30% | Clean ingestion→memory→retrieval→briefing pipeline; role-aware data model; modality-decoupled seam |
| Problem value & impact | 25% | Authentic pain (nobody remembers your game); B2B2C path — solo players *and* coaches tracking students |
| Presentation & documentation | 15% | Tasteful dashboard + this architecture doc + seeded multi-session demo |

**Track fit — the official MemoryAgent brief names three focus areas; Rally answers each with a
concrete mechanism (use this language in the deck):**

| Official focus area | Rally mechanism |
|---|---|
| "Efficient memory storage and retrieval" | Cursor-based consolidation (each run reads only new observations, O(new data)) + embedding recall over episodes and patterns |
| "Timely forgetting of outdated information" | Mechanical strength decay (×0.85 per unreinforced run) with a fade floor, plus a `resolved` lifecycle for fixed weaknesses |
| "Recalling critical memories within limited context windows" | Briefing context is assembled, not dumped: strength-ranked patterns + score deltas + top-K similar episodes, ~2k tokens regardless of history length |

## 3. Scope

**In (must ship — text-only is a complete, demoable product):**
- Log a session via text note → structured `Observation`s (Qwen).
- Three-tier memory: episodic log → semantic patterns (consolidation + decay) → derived state.
- Embedding retrieval → personalized pre-session briefing.
- Tasteful trainee dashboard: entry streak, per-dimension scores, overall score, memory timeline.

**Stretch (planned for, cleanly cut-able):**
- Video-clip ingestion via Qwen-VL → same `Observation` schema (qualitative, not biomechanics).
- Trainer read-only view over multiple trainees + focus-setting.

**Out (explicitly not doing):**
- Court booking / reminders (brittle, not defensible).
- Pose-estimation / kinetic-chain form analysis (too heavy for the week).
- Multi-agent orchestration (over-engineering for this problem).

## 4. Architecture

```mermaid
flowchart TB
    subgraph Input["Input Layer"]
        T["Text note"]
        V["Video clip (stretch)"]
    end

    subgraph Ingest["Ingestion — modality-decoupled"]
        II["Ingestor interface<br/>→ List&lt;Observation&gt;"]
        TI["TextIngestor<br/>(Qwen text)"]
        VI["VideoIngestor<br/>(Qwen-VL)"]
    end

    subgraph Memory["Memory Core"]
        EP["Episodic store<br/>(append-only sessions)"]
        CON["Consolidation<br/>(Qwen summarize + decay)"]
        SEM["Semantic memory<br/>(patterns about the player)"]
        DER["Derived state<br/>(dimension scores, focus)"]
    end

    subgraph Retrieval["Retrieval & Reasoning"]
        EMB["Embeddings index<br/>(Qwen embeddings, cosine)"]
        BRF["Pre-session briefing<br/>(Qwen reasoning)"]
    end

    subgraph Out["Output"]
        DASH["Dashboard<br/>streak · scores · memory timeline"]
        TRV["Trainer view (stretch)"]
    end

    T --> II
    V --> II
    II --> TI
    II --> VI
    TI --> EP
    VI --> EP
    EP --> CON --> SEM
    SEM --> DER
    EP --> EMB
    SEM --> EMB
    EMB --> BRF
    SEM --> BRF
    DER --> BRF
    DER --> DASH
    SEM --> DASH
    EP --> DASH
    DER --> TRV
    SEM --> TRV

    OSS[("Alibaba OSS<br/>video/blobs")] -.-> VI
    DB[("SQLite<br/>episodic · semantic · scores · vectors")] -.-> Memory
```

**Key seam:** everything downstream of `Ingestor` consumes only `Observation`s and never
knows the modality. Ship `TextIngestor` first; add video by writing one class, changing
nothing else.

### 4.1 Memory mechanics — precise spec

`Observation` = `{ stroke, situation, outcome, error_pattern, confidence (0–1), source_ref }`
— the normalized unit every ingestor emits. `source_ref` convention: **text** → short verbatim
quote from the note; **video** → timecode range (`"00:42–00:55"`). Each session row records
`source` (`text` | `video`), `media_ref` (OSS URL for clips), and `ingest_model` — so any
episode can be re-analyzed later by a stronger multimodal model and all downstream memory
re-derived, with zero schema change (append-only truth makes re-ingestion a pure re-derive).

**Tier 1 — Episodic (append-only truth).** One row per logged session: the verbatim note /
clip ref plus its extracted observations. Never mutated by anything downstream.

> *"Played 2h with Alex. Backhand slice kept sailing long whenever he pushed me deep. Serve
> felt great — maybe 6 aces."* →
> `{stroke: backhand, situation: "pushed deep", outcome: "slice sails long", error_pattern: "slice floats long under depth pressure", confidence: 0.8, source_ref: "slice kept sailing long…"}` ·
> `{stroke: serve, outcome: "strong day, ~6 aces", confidence: 0.9, …}`

**Tier 2 — Semantic patterns (consolidated, mutable, derived).** Plain-English statements
about the *player*, not about one session — e.g. *"Backhand slice floats long when stretched
deep — seen 4×, last Jul 5."* Each has `strength`, `reinforced_count`, `evidence` (session
ids), and `status ∈ {active, faded, resolved}`. **All strength math is code; the LLM only
proposes ops.**

Consolidation runs once per ingested session (cursor-based, §9.1):

- **Input:** observations newer than the cursor + all current patterns `(id, statement, strength, status)`.
- **LLM output (strict JSON):**
  `{ new_patterns: [{statement, dimension}], strengthen: [pattern_id], resolve: [{pattern_id, evidence}], session_ratings: {dimension: 0–100} }`
- **Code applies, mechanically:**
  - `new_pattern` → strength **0.5**, status `active`
  - `strengthen` → `strength += 0.3 × (1 − strength)`; `reinforced_count += 1`; reactivates a `faded` pattern
  - every `active` pattern **not** strengthened this run → `strength ×= 0.85`
  - `strength < 0.25` → status `faded` (hidden from briefing + main UI, kept in DB forever)
  - `resolve` → status `resolved` — a weakness the player fixed; surfaces as a win, not a deletion

Numbers worth saying out loud in the demo: a never-reinforced pattern fades after **~5
sessions** (0.5 → 0.43 → 0.36 → 0.31 → 0.26 → faded); three reinforcements lift 0.5 → **0.83**.
The three constants (decay 0.85, boost 0.3, floor 0.25) live in one config block.

**Tier 3 — Derived state (pure computation, no LLM).** For each dimension rated in this
session's `session_ratings`: `score ← 0.35 × rating + 0.65 × score` (EWMA, start 50), appended
to `score_history` for trend charts. Overall = mean of the six dimensions. **Current focus** =
lowest-scoring dimension that has an active pattern with strength ≥ 0.6 (deterministic rule).

**Briefing context budget** — the answer to the track's "recall critical memories within
limited context windows": the briefing prompt is *assembled, not dumped* — top 8 active
patterns by strength · all six scores with last deltas · last 2 session summaries · top 3
episodic snippets by cosine similarity (query = current-focus statement). ~2k tokens total no
matter how long the history grows.

### 4.2 How the three tiers appear in the UI

Users never see the words "episodic / semantic / derived" — those are architecture terms for
the README and judges. The product metaphor: **journal → scouting report → report card.**

| Tier | Internal | UI name | UI form |
|---|---|---|---|
| Episodic | `sessions` + `observations` | **Journal** | Timeline cards: your note verbatim + "what Rally noticed" chips underneath |
| Semantic | `patterns` | **Scouting Report** (subtitle: "what Rally knows about your game") | Plain-English cards; strength rendered as a confidence bar + "seen 4×, last Jul 5"; fading cards grey out with a "fading" tag; `resolved` cards get a ✓ "improved" badge |
| Derived | `dimension_scores`, focus, streak | **Dashboard** (top of screen) | Radar chart, overall score, streak, current focus — plain numbers, no memory jargon |

After each logged session, show a one-line diff banner sourced from `consolidation_runs`:
*"Rally updated its notes: 2 new · 1 reinforced · 1 fading."* That single element makes the
memory loop visible to judges without explaining any theory — memory *evolution* is the demo.

## 5. Tech stack

- **Models (Qwen Cloud API):** `qwen-plus` for extraction/consolidation/briefing (cheaper —
  mind the $40 voucher), `qwen-max` only where reasoning quality matters, `qwen-vl-max` for
  video (stretch), `text-embedding-v3` for retrieval.
- **Backend:** Python + FastAPI (good for LLM orchestration). Thin, typed service layer around
  the memory pipeline.
- **Storage:** SQLite for episodic + semantic + scores; embeddings stored as blobs with
  in-process cosine search (single-user → no vector DB needed). Alibaba OSS for video clips.
- **Frontend:** React + Vite + Tailwind; Recharts for the dimension radar / trend charts.
  This is where "taste" lives — keep it clean, calm, one strong screen.
- **Deploy (Alibaba Cloud, required):** one small **ECS** instance running FastAPI and serving
  the built React app — fewest moving parts for a solo. (Function Compute + OSS static hosting
  is the serverless alternative if ECS setup drags.)
- **Repo:** single mono-repo, `backend/` + `frontend/`, README with this architecture.

## 6. One-week plan (Jul 2 → Jul 9)

**Principle:** de-risk the two scary things *first* (Alibaba deploy, and the memory core), keep
text-only shippable at every checkpoint, and protect ~1.5 days at the end for video + deck.

| Day | Date | Focus | Done = |
|---|---|---|---|
| 0 | Thu Jul 2 (today) | **Setup & de-risk deploy** — Qwen key + $40 voucher, Alibaba account, scaffold FastAPI+React, one live `qwen-plus` call, deploy skeleton to ECS, define DB schema | "Hello Qwen" runs on Alibaba, schema written |
| 1 | Fri Jul 3 | **Text ingestion** — `Observation` schema, `TextIngestor` (Qwen structured extraction), episodic write, "add session" endpoint + form | A note becomes stored observations |
| 2 | Sat Jul 4 | **Memory core** (biggest day) — consolidation prompt, decay, semantic memory, EWMA dimension scoring | Multiple sessions produce evolving patterns + scores |
| 3 | Sun Jul 5 | **Retrieval + briefing** — embeddings, cosine recall, briefing grounded in memory | Session-1-vs-session-8 briefing difference is visible |
| 4 | Mon Jul 6 | **Dashboard** — streak, dimension radar, overall score, memory timeline, briefing view; make it tasteful | One polished screen worth demoing |
| 5 | Tue Jul 7 | **Video ingestion (stretch / cut-line)** — `VideoIngestor` via Qwen-VL → same schema, OSS upload. If behind, cut here; text-only still complete | Clip → observations, OR clean cut decision |
| 6 | Wed Jul 8 | **Polish & freeze** — seed 8–10 realistic sessions so memory looks mature, bug-fix, final deploy, trainer read-only view if time | Code freeze on Alibaba, demo data seeded |
| 7 | Thu Jul 9 | **Submit** — record **<3-min** demo (script the session-1-vs-session-8 arc tightly), export architecture diagram, write project description, capture deployment-proof recording, submit on Devpost **before 2:00pm PDT** | Devpost submission complete |

**Hard cut-line:** if Day 4 ends and the dashboard/briefing aren't solid, drop video entirely
and spend Day 5 polishing the text-only experience. A finished, tasteful text agent beats a
broken multimodal one.

### Status log

**End of Day 0 (Thu Jul 2)** — done except the live ECS deploy:
- ✅ Backend skeleton (FastAPI + SQLite): `/api/health`, `/api/hello-qwen`; full memory
  schema written and applied (9 tables incl. `consolidation_runs`, cursor seeded).
- ✅ Live `qwen3.7-plus` call verified end-to-end through the backend (DashScope intl).
- ✅ Frontend scaffold (Vite + React 19 + Tailwind v4 + Recharts) with `/api` dev proxy;
  Day-0 status page; production build passes and FastAPI serves the built bundle +
  SPA fallback from one process (verified).
- ✅ Deploy kit: `deploy/deploy.sh` (local build + rsync) and `deploy/rally.service`
  (systemd, port 80); README with run/deploy instructions.
- ✅ Repo public at https://github.com/shakewingo/Rally.
- ⏳ ECS deploy blocked on Alibaba account verification review (pay-as-you-go, x86,
  Ubuntu, key pair created). First thing once approved: create instance → one-time prep
  in `deploy/deploy.sh` header → deploy + smoke test. Rolls into Day 1.

**Sat Jul 4 — ECS deploy live; Day 0 fully closed:**
- ✅ Alibaba verification passed; pay-as-you-go x86 Ubuntu instance up, login `ecs-user`.
- ✅ Deploy kit reworked for `ecs-user` + key auth: one-time prep factored into
  `deploy/prep.sh` (uv, `/opt/rally`, `.env` with the DashScope key, systemd unit);
  `deploy/deploy.sh` takes `ECS_SSH_KEY`, uses `sudo systemctl`.
- ✅ Deployed and verified from the public internet at **http://8.149.134.170** —
  `/` serves the SPA, `/api/health` shows the schema, `/api/hello-qwen` returns a live
  `qwen3.7-plus` reply generated on the instance. Port 80 open in the security group.
- ✅ VPN TUN users added a `DIRECT` split-tunnel rule for `8.149.134.170/32` to reach it with the VPN on.
- TODO: slow QwenCloud model calling enhancement

**Sat Jul 4 — Day 1 (text ingestion) done:**
- ✅ `Observation` model (stroke enum coercion, confidence clamping), extraction prompt +
  `parse_observations` (fence-stripping, strict JSON contract), `TextIngestor.extract`.
- ✅ Episodic writes with raw-fallback: extraction failure stores the note with
  `status='failed'`, zero observations, 201 — user input is never lost.
- ✅ `POST /api/sessions` + `GET /api/sessions` (journal, newest-first); frontend
  add-session form + journal cards with "what Rally noticed" observation chips.
- ✅ TDD: 16 unit/API tests (LLM faked at the `qwen.chat` seam) + opt-in `-m live` test;
  end-to-end verification with live Qwen: realistic note → 4 grounded observations
  (slice/serve/competition/forehand, verbatim source_refs), non-tennis note → 0 obs,
  edge probes (empty/malformed/missing/wrong-method) all clean.
- ✅ Real seed corpus: 67 actual coaching notes (lessons 15–94, Chinese) cleaned from
  `data/demo.text` → `data/seed_sessions.jsonl`, mocked ~2-lessons/week cadence ending
  Jul 1 (`data/build_seed.py`); `backend/scripts/seed.py` replays them through the live
  API (`--limit/--start` control token spend). Live-verified: Chinese notes → English
  observations with verbatim Chinese source_refs; stroke-specific lessons map right
  (31→backhand, 55→serve). Full 67-session run deferred to Day 2 so sessions replay
  through the complete memory loop (extraction + consolidation together).
- ✅ Seeding surfaced a real bug, fixed with a regression test: request-scoped SQLite
  connections cross FastAPI threadpool threads → intermittent 500s; now
  `check_same_thread=False` (connection still request-scoped, used sequentially).

**Sat Jul 4 — Day 2 (memory core) done:**
- ✅ `consolidate.run_consolidation`: cursor-based (reads only `sessions.id > cursor`,
  advances after); one `qwen3.7-plus` call proposes strict ops
  (`new_patterns/strengthen/resolve/session_ratings`), code applies all math.
- ✅ `memory.apply_ops` (pure, no LLM): strength 0.5 new · `+=0.3×(1−s)` strengthen ·
  `×0.85` decay on untouched actives · `<0.25` → faded · resolve → resolved · EWMA
  `0.35×rating+0.65×score` scores + history. Order guarantees new/strengthened
  patterns never decay the same run.
- ✅ Failure-safe: parse/LLM error logs `consolidation_runs status='failed'`, leaves
  cursor + patterns + scores untouched (retryable) — the nanobot raw-fallback discipline.
- ✅ `POST /api/consolidate` (returns the diff), `GET /api/patterns` (faded hidden),
  `GET /api/scores` (six dims + overall + focus); journal shows a "Rally updated its
  notes: N new · N reinforced · N fading" banner after each log.
- ✅ Seed replay gained `--lessons` (curated subset) + `--consolidate` (per-session)
  so a demo corpus evolves memory incrementally, one `consolidation_runs` row per session.
- ✅ TDD: pattern-math + parse-ops unit tests (real SQLite, no mocks) incl. the PLAN
  demo numbers (never-reinforced → faded in ~5 runs; 3× → 0.83; EWMA 40 → 46.5); API
  tests faking `qwen.chat` (happy/no-op/failure/strengthen/faded) + one `-m live` e2e.
  Fast suite: 46 passing (was 16).

**Sat Jul 5 — Day 3 (retrieval + briefing) done:**
- ✅ `briefing.assemble_context`: bounded memory packet (top-8 active patterns by strength +
  six scores with deltas + focus + resolved wins) via pure SQL over Day-2 memory — no raw
  logs, no embeddings (the evidence graph already encodes relevance; decision recorded in
  the Day-3 spec).
- ✅ `briefing.generate_briefing`: one `qwen3.7-plus` reasoning call turns the packet into
  4–6 sentences of advice; stored to `briefings` with `context_json` (traceable). Thin memory
  → generic brief, rich memory → specific brief — same code, the demo money-shot.
- ✅ `POST /api/briefing` (generate + store + return with grounding) · `GET /api/briefing`
  (latest); frontend "Before your next session" card with the advice + a grounded-in chip row,
  refreshed after each logged session.
- ✅ TDD: assembly/delta/generation unit tests (real SQLite; `qwen.chat` faked) + API tests
  (post/get/null/thin-memory) + one `-m live` e2e. Fast suite: 54 passing (was 46).

**Sun Jul 6 — Day 4 (dashboard) done:**
- ✅ Per-pattern `last_change` (auto-migrated) set by `apply_ops`; `list_patterns` derives a
  Scout-Report `tag` — new / reinforced / **fading** (active + declined this run) / resolved /
  faded — the precise per-session semantics, not a lifetime heuristic.
- ✅ Journal enriched: each session carries its consolidation diff (join `consolidation_runs`
  on `cursor_end`); `/api/scores` gained per-dimension `delta` + weekly `streak` (from session
  dates, Monday-keyed).
- ✅ React dashboard (warm-paper aesthetic, Instrument Sans + IBM Plex Mono): SVG radar,
  dimensions with deltas, overall + streak, current focus, briefing card, **Scout Report**
  (pattern cards + status tags) and **Journal** (raw log + diff tags). Removed the redundant
  "last entry" section per review. Split into focused components (Dashboard/ScoutReport/Journal).
- ✅ TDD: last_change/tag, journal-diff, streak, score-delta tests. Fast suite: 70 passing
  (was 54). Frontend builds clean; stack verified serving with matching GET contracts.

**Sun Jul 6 — Day 5 (video ingestion) done:**
- ✅ `qwen.vl_chat` VL model boundary (`qwen3-vl-plus`, configurable fps); `ingest.extract_video`
  reuses `parse_observations` verbatim (VL prompt in `prompts/video_extraction_*.jinja`).
- ✅ `video.py`: URL pre-flight (scheme/ext/HEAD, warn-allow on HEAD failure for presigned URLs)
  + OSS upload (`upload_clip`, public-read, container-preserving mp4/mov/m4v/webm via
  `VIDEO_CONTENT_TYPES`).
- ✅ `sessions._finalize` refactor shared by text + video; `log_video_session` (source='video',
  raw_note='', media_ref kept on failure); `find_duplicates` scoped to text +
  `find_duplicate_media` for clips.
- ✅ API: `SessionIn` exactly-one-of note/video_url; `create_session` video branch (422
  pre-flight, 409 dup-clip); `POST /api/uploads` (multipart → OSS → `{video_url}`).
- ✅ Frontend: Text/Clip intake toggle with client-side `<video>.loadedmetadata` size/duration
  pre-check + upload/URL paths; Journal renders inline `<video>`.
- ✅ Deploy: OSS/VL env vars shipped to the ECS `.env` via `prep.sh`; `oss2` +
  `python-multipart` deps added.
- ✅ Tests: fast suite ~106 passing (VL/HEAD/OSS faked) + one opt-in `-m live` video test.

## 7. Deliverables checklist (Devpost official rules, verified Jul 3)

**Deadline: Jul 9, 2026, 2:00pm PDT.** Judging Jul 10–31; winners ~Aug 7. MemoryAgent prize:
$7,000 cash + $3,000 credits (+ top-10 honorable mentions $500/$500, top-10 blog posts $500/$500).

- [ ] GitHub repo, public, **with an open-source LICENSE file** (hard requirement)
- [ ] **Proof of Alibaba Cloud backend deployment**: link to a code file showing Alibaba
      Cloud services/API usage **+ a screen recording** demonstrating it running there
- [ ] **Architecture diagram** showing how components connect (the §4 mermaid, exported)
- [ ] Demo video **< 3 minutes** (not 5!), public on YouTube/Vimeo/Youku, showing the
      functional project — script the session-1-vs-session-8 arc to fit
- [ ] Text description of features & functionality + track identification (Track 1: MemoryAgent)
- [ ] Uses Qwen models on Qwen Cloud (README documents which models, where)
- [ ] *Optional but cheap:* blog/social post on the build journey — separate $500 prize pool,
      stackable with the grand prize

## 8. Risks & mitigations

- **Alibaba deploy eats the final day** → prove the deploy pipeline on Day 0, not Day 7.
- **Memory looks thin in the demo** → seed 8–10 realistic sessions so patterns are mature.
- **Video scope creep** → hard cut-line at Day 5; text-only is the real deliverable.
- **Qwen-VL over-promises** → frame video as *qualitative* observation, never biomechanics.
- **$40 token budget** → default to `qwen-plus`, cache extractions, avoid re-consolidating
  unchanged history.
- **Solo bandwidth** → every checkpoint leaves a shippable text-only build; scope shrinks
  gracefully, never breaks.
- **3-minute video ceiling** (rules say <3 min, not 5) → the demo can carry only one story:
  session-1 briefing vs session-8 briefing, with the "Rally updated its notes" banner as the
  visible memory loop. Everything else is a screenshot in the description, not video time.

## 9. Technique notes — patterns borrowed from nanobot

> Source: deep architecture review of `HKUDS/nanobot` (memory/consolidation subsystem) vs
> Claude Code — see `~/Desktop/Code.nosync/nanobot/my-roadmap/code-review.md`. Rally's memory
> core (episodic → consolidation + decay → semantic → derived) is the same shape as nanobot's
> `history.jsonl` → Dream/Consolidator → `MEMORY.md` pipeline, so these transfer directly.

### Adopt (slots into Day 2 memory core; near-zero extra cost)

1. **Cursor-based consolidation** (nanobot `.dream_cursor`). Keep a monotonic
   `consolidation_cursor` (last consolidated observation/session id) in SQLite. Each
   consolidation run reads only *new* observations + current semantic memory — cost is
   O(new data), idempotent, re-runnable. This is the concrete mechanism behind the
   "$40 budget / avoid re-consolidating unchanged history" mitigation in §8.
2. **Append-only truth + derived views** (ContextGovernor discipline: never mutate persisted
   history; govern a copy). Episodic store is immutable truth; semantic patterns and dimension
   scores are *recomputed views*. Decay never deletes an episode — it only lowers a strength
   value in the semantic layer. Payoff: memory is auditable (timeline = replay), and a better
   consolidation prompt later can wipe + re-derive semantic memory with zero data loss.
3. **Consolidation as a constrained reflection job** (Dream: memory writes get the narrowest
   powers). Consolidation is a dedicated Qwen call emitting strict JSON ops —
   `strengthen[] / decay[] / new_pattern[]` against existing patterns — not a freeform
   summary. Code applies the strength math; the LLM only proposes. Mechanical decay,
   debuggable loop.
4. **Raw fallback on extraction failure** (nanobot `raw_archive`). If Qwen structured
   extraction fails on a note, store the raw note in episodic with `observations: []` and mark
   for retry. Never lose user input to a parse error — one try/except.
5. **Consolidate only at clean boundaries** (nanobot & CC both: never cut mid tool-chain).
   Rally invariant: consolidation runs at *session* boundaries after ingestion completes,
   never on partial observations.
6. **Memory as human-readable, inspectable state** (both systems: Markdown/JSONL, no opaque
   vector store). Semantic patterns are plain-English statements with metadata — "backhand
   slice floats long under pressure — strength 0.82, reinforced 3×, last seen Jul 5" — shown
   verbatim in the memory timeline. For the MemoryAgent track, *showing the memory evolve*
   beats any chart.
7. **Observability on the memory loop** (top recommendation in the review). Log every
   consolidation run (input observations; patterns created/strengthened/fading) to a
   `consolidation_runs` table. That table *is* the memory-timeline UI for free, and it's how
   we debug "why did session 8's briefing say that?" (Day 2–4.)

### Explicitly not borrowing (and why — useful if judges ask)

- Channel adapters, tool loop, self-healing context pipeline, subagent system: those solve
  "unattended agent survives indefinitely"; Rally is a request/response pipeline, not a
  long-running agent loop.
- nanobot's own lesson backs the §3 "no multi-agent orchestration" cut: its subagents are
  deliberately serial, non-nested, 1-concurrent — *simplicity is risk control, not a
  capability gap*. Cite this if asked why Rally isn't multi-agent.

### README/deck line (rubric: 30% technical depth)

> Consolidation design follows the cursor + append-only-truth + derived-views pattern used by
> production agent frameworks (nanobot, Claude Code) — with a structured-ops reflection step
> so decay is mechanical, memory is replayable, and every briefing is traceable to the
> observations that produced it.


## My Scatchpad
1. raw session log -> several observations -> consolidate (new/resolved/strengthened) -> updated pattern (active/faded/resolved with decaying in consideration during fading) -> breifing (top-K patterns, scores etc.) -> dashboard (scores, streak, focus)

TODO: 
1. Enhance accuracy of consolidation

- status tracking

  last_change: resolved/fading/reinforced/new
  status: active/faded/resolved

  - if this time is observed and historical status: resolved/faded -> reopened -> current status: active, last_change: resolved/faded
  - if this time is observed and historical status: active -> reinforced -> status: active, last_change: reinforced if historical reinforced_count >= 1 else new
  - if this time is not observed, then historical active status will be fading -> current status: active/faded, last_change: active/fading depends on if strength < 0.25
  - if this time is observed and not exist in all historical status -> current_status: active, last_change: null, current reinforce_count=1

- judgement accuracy
  How to improve 合并pattern？决定resolve?


2. Bilingual support
3. Hint about about status def