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

    subgraph Memory["Memory Core — MemoryAgent"]
        EP["Episodic store<br/>append-only sessions + valence obs"]
        FAST["Fast loop · run_pattern<br/>Qwen matches obs→patterns;<br/>rule-based state machine"]
        SEM["Semantic patterns<br/>narrow mechanisms<br/>active/resolving/resolved/faded"]
        SLOW["Slow loop · run_concepts<br/>cluster patterns (noisy-OR)"]
        CPT["Concepts → 5 frameworks<br/>emergent mechanism axis"]
        DER["Derived state<br/>stroke scores · framework health · focus"]
    end

    subgraph Retrieval["Reasoning"]
        BRF["Pre-session briefing<br/>(Qwen; assembled from memory, no raw logs)"]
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
    EP --> FAST --> SEM
    SEM --> SLOW --> CPT
    SEM --> DER
    CPT --> DER
    SEM --> BRF
    CPT --> BRF
    DER --> BRF
    DER --> DASH
    SEM --> DASH
    CPT --> DASH
    EP --> DASH
    DER --> TRV
    CPT --> TRV

    OSS[("Alibaba OSS<br/>video/blobs")] -.-> VI
    DB[("SQLite<br/>episodic · patterns · concepts · scores")] -.-> Memory
```

**Key seam:** everything downstream of `Ingestor` consumes only `Observation`s and never
knows the modality. Ship `TextIngestor` first; add video by writing one class, changing
nothing else.

### 4.1 Memory mechanics — precise spec

> **Redesigned Jul 7–8.** Full detail: `docs/superpowers/specs/2026-07-07-memory-core-redesign-design.md`.
> Two axes (stroke + framework), three tiers (episodic → patterns → concepts → derived), two
> consolidation timescales. One `Consolidator` owns both loops; the LLM only proposes ops, code
> applies all math.

`Observation` = `{ stroke, situation, outcome, error_pattern, confidence, source_ref,
evidence_type, recurrence_marker, intensity }`. The **valence fields** are the fix for the
strengthen-vs-resolve confusion: `evidence_type ∈ {issue, improvement, reminder, neutral}` is
classified **at extraction** (the whole note is visible), so a line's *meaning* — a current
fault, a claimed win, a coaching cue, or nothing — survives into consolidation instead of being
re-guessed from a terse pattern later. `recurrence_marker` flags the note's own regression
language ("又回去啦"); `intensity` is reserved. `source_ref`: text → verbatim quote; video →
timecode. Sessions record `source`/`media_ref`/`ingest_model` so any episode can be re-analyzed
and all derived memory re-computed (append-only truth ⇒ re-ingestion is a pure re-derive).

**Tier 1 — Episodic (append-only truth).** One row per session: verbatim note/clip + its
valence-typed observations. Never mutated.

**Tier 2 — Semantic patterns (fast loop, per session).** Each pattern is ONE **narrow
mechanism** ("left shoulder drops from its braced position"), with `strength`, counters,
`evidence` (session ids), `status ∈ {active, resolving, resolved, faded}`. The LLM only
**connects** — `{ matches: [{observation_id, pattern_id}], new_patterns: [{statement,
dimension, observation_ids}], session_ratings: {dimension: 0–100} }` — it does *not* judge
strengthen/resolve/relapse. **Code runs a deterministic state machine** (`Consolidator`,
`reduce_evidence` → `pattern_transition`, one unit test per cell):

- `issue` → reinforce (`strength += 0.3×(1−strength)`); **relapse** if the note self-reports
  recurrence, or the pattern was `resolved`/`faded`; else reactivate a `faded` one.
- `improvement` → active → `resolving` → `resolved` (gates: K=2 improvements, S=2 silent runs).
- `reminder` → sustain without boosting; a reminder-only streak (M=3) starts a gentle fade.
- `neutral` / not-mentioned → decay `strength ×= 0.85`; `< 0.25` → `faded`.

Every run stamps a `last_change` event (`new/reinforced/improving/resolved/relapsed/reactivated/
fading/faded`) that doubles as the diff-banner count. Demo number preserved: a never-reinforced
pattern fades in ~5 runs. Constants (decay 0.85, boost 0.3, floor 0.25, K/S/M) in one config block.

**Tier 2.5 — Concepts → frameworks (slow loop, every N sessions / when unclustered piles up).**
A second, longer-timescale consolidation clusters narrow patterns into emergent **concepts**
(role-based — "left shoulder" splits into *stability* vs *rotation*), each docked to one of **5
fixed frameworks** (trunk stability · kinetic chain · footwork & positioning · contact & timing ·
serve mechanics). Concept `strength` = noisy-OR of its members; `valence_state` derived from
member lifecycle. **This is where abstraction happens** — patterns stay narrow/ephemeral,
concepts are the durable cross-stroke limiters (e.g. shoulder-stability surfaces across forehand,
backhand *and* serve). Append-only provenance in `concept_runs`; v1 ops = `assign` + `new_concept`
(merge/split deferred). This directly answers the track's "efficient storage / recall critical
memories" — a self-reorganizing memory, not a flat list.

**Tier 3 — Derived state (no LLM).** Stroke scores EWMA (`0.35×rating + 0.65×score`, start 50) +
`score_history` for trends. *Planned (Phase 4):* framework **health** derived from concept states
+ **root-cause focus** on the framework axis (the stroke axis can't see mechanism patterns).

**Briefing** — *assembled, not dumped*: a bounded memory packet (top active patterns + resolved
wins + six scores/deltas + focus), ~2k tokens regardless of history length, reasoned over by one
Qwen call. *Planned (Phase 5):* framework-first packet — headline limiter · cross-stroke transfer
gap · regression alerts · wins.

### 4.2 How the three tiers appear in the UI

Users never see the words "episodic / semantic / derived" — those are architecture terms for
the README and judges. The product metaphor: **journal → scouting report → report card.**

| Tier | Internal | UI name | UI form |
|---|---|---|---|
| Episodic | `sessions` + `observations` | **Journal** | Timeline cards: your note verbatim + "what Rally noticed" chips underneath |
| Semantic | `patterns` | **Scouting Report** (subtitle: "what Rally knows about your game") | Plain-English cards; strength as a confidence bar + "seen 4×"; lifecycle badges — new / strengthened / improving / **relapsed** / resolving / ✓ resolved / fading |
| Concepts | `concepts` | **Framework tree** (grouped inside the Scout Report; *planned Phase 6*) | narrow patterns nested under emergent mechanisms → 5 frameworks — the durable cross-stroke limiters |
| Derived | `dimension_scores`, framework health, focus, streak | **Dashboard** (top of screen) | Radar, overall, streak, current focus; a **Framework Progress** strip (*planned Phase 4/6*) |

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

**Tue Jul 7 – Wed Jul 8 — Memory Core Redesign (accuracy + self-evolution):**
The demo surfaced a real ambiguity — a note like "核心始终收紧" can't be told apart from a *problem*
vs a *reminder* vs a *win* once flattened to a terse pattern, so the old loop misjudged
strengthen-vs-resolve. The redesign fixes that and adds a self-evolving mechanism axis. Full
spec: `docs/superpowers/specs/2026-07-07-memory-core-redesign-design.md`; plan:
`docs/superpowers/plans/2026-07-07-memory-core-redesign.md`.

- ✅ **Valence-typed extraction** (Phase 1): every `Observation` now carries `evidence_type`
  (issue|improvement|reminder|neutral), `recurrence_marker`, `intensity` — classified where the
  full note is visible, so meaning survives into consolidation instead of being re-guessed.
- ✅ **Fast loop = decoupled matching + rule-based state machine** (Phase 2): the LLM's job
  shrank to *connecting* observations to patterns (`matches`/`new_patterns`); it no longer judges
  strengthen/resolve/relapse. Code derives each pattern's evidence valence and runs a strict,
  deterministic state machine — statuses `active/resolving/resolved/faded`, events
  `new/reinforced/improving/resolved/relapsed/reactivated/fading/faded`, one unit test per
  transition-table cell. **Relapse fires on a self-reported recurrence** ("又回去啦"), not only on a
  fix we'd recorded.
- ✅ **Slow loop = concept → framework layer** (Phase 3): a second, longer-timescale
  consolidation clusters *narrow* mechanism patterns into emergent **concepts**, each docked to
  one of **5 fixed frameworks**. Concept strength = noisy-OR of members; clustering is role-based
  (splits "left shoulder" into stability vs rotation). Append-only provenance (`concept_runs`);
  v1 = `assign` + `new_concept` (merge/split deferred).
- ✅ **Class modularization + refactor:** the memory core is now `MemoryAgent` composing
  `EpisodicStore` (truth) · `Consolidator` (both loops, one shared `_reflect` spine +
  parameterized cursor/run-log) · `Memory` (reads); briefing folded in. **All** consolidation
  logic (parse / state machine / math) lives inside `Consolidator` as sectioned `@staticmethod`s
  — nothing floats at module scope. Prompts renamed `consolidation_* → pattern_*`; `run → run_pattern`.
- ✅ **Accuracy fixes from real-data testing** (`backend/scripts/seed_inspect.py` — seed chosen
  lessons, print the DB state): consolidation keeps patterns **mechanism-narrow** (no catch-all
  bundles) so the concept layer can abstract. Seeding the 7-lesson arc reproduces the intended
  memory — shoulder-stability (0.72) & preparation-pacing (0.78) surface as cross-cutting
  limiters, the lesson-47 relapse fires, and the briefing reads like a coach.
- Slight renaming for strength -> severity, and change from noisy_OR to average for concept strength calculation(resolved included)
- Suite ~150+ green (LLM faked at the `qwen.*` seam). ⏳ Remaining: framework-axis scoring +
  root-cause focus (Phase 4), framework-first briefing (Phase 5), Framework Progress strip +
  hierarchical Scout Report UI (Phase 6). Open design note (carried to Phase 4): reconcile
  `strength` semantics — pattern weakness-*salience* vs concept/framework *health* (inverse).

**Thu Jul 9 — Memory Core Redesign (dual-axis focus + dual-axis briefing) and UI enhancement:**
- ✅ Refer `docs/superpowers/plans/2026-07-07-memory-core-redesign.md` and `docs/superpowers/plans/2026-07-09-polishing-loop.md` for more details
- The polish loop is for using stronger model as a evaluation loop to judge current system quality

**Thu Jul 9 – Fri Jul 10 — Bilingual UI (EN / 中):**
A manual header toggle switches the whole UI between English and Chinese. Content stays
English-canonical (traceable); the Chinese view is a derived layer. Plan:
`docs/superpowers/plans/2026-07-09-bilingual-ai-content.md`.

- ✅ **Method — two translation layers behind one `t()`/`lang` seam.** `LangProvider`
  (`LangContext`, persists `rally-lang` in localStorage) + a `useTranslate()` hook that returns a
  `t(text)` fn subscribed via `useSyncExternalStore`.
  - **(b) Static dictionary — fixed enums & UI chrome, instant, no network.** `DIM_LABEL_ZH`,
    `FRAMEWORK_LABEL_ZH`, `BAND_LABEL_ZH`, tag `labelZh` in `types.ts` (label fns took a `lang`
    param, threaded through every call site) + a curated `ui-zh.ts` for all headings/buttons/
    captions, seeded into the translation cache so the chrome flips instantly.
  - **(a) Alibaba Cloud Machine Translation SDK — free-form AI prose.** `POST /api/translate`
    (`aliyun-python-sdk-alimt`, `AcsClient` + `TranslateGeneralRequest`, auto→zh, chunked ~4000
    chars via `ThreadPoolExecutor` max 3 workers) translates briefing text, pattern statements,
    observations, concept labels; results cached in localStorage. Credentials default to OSS
    key/secret (`ALIMT_ACCESS_KEY_ID` / `ALIMT_ACCESS_KEY_SECRET`), region `cn-hangzhou`.
  - **Never translated:** `raw_note` (user's verbatim words) and the "Rally" brand; source strings
    already containing Han are skipped (no zh→zh round-trip).
- ✅ **Issue 1 — toggle froze the UI in English for 7–22 s.** All ~176 on-screen strings went in
  one giant batch; the Alibaba MT endpoint rate-limited the single-batch request. **Fix:** `flush()`
  splits pending into parallel 24-string chunks and commits each on arrival → progressive,
  non-blocking.
- ✅ **Issue 2 — fixed labels never translated (443 DOM nodes stuck English):** dimensions,
  frameworks, bands, tags, `focus:`/`stroke:`, concept labels rendered via bare label fns.
  **Fix:** the static-dictionary layer above (label fns now `lang`-aware; concept labels + prose
  routed through `t()`).
- ✅ **Issue 3 — `raw_note` was being translated** (spec violation + batch bloat; 67/176 strings
  were already-Chinese notes). **Fix:** dropped `t(raw_note)`; `t()` early-returns any Han text.
- ✅ **Issue 4 — cache poisoning (the "briefing/Scout patterns won't translate even after waiting"
  bug).** The pre-fix giant batch mangled the backend's `---` separator split, so `translations[i]
  || t` cached the **original English** and persisted it; later builds read that stale value and
  never re-fetched, so long prose stayed English permanently. **Fix:** versioned the cache key
  (`rally-zh` → `rally-zh-v2`, legacy key removed on load) and stopped caching identity/empty
  results (only store a translation that is non-empty and differs from the source, so failures
  retry instead of poisoning).
- ✅ **Verification** — drove the real page via Chrome DevTools Protocol (load EN → toggle →
  measure): ~500 Chinese DOM nodes by 0.3 s (static layer), converging to only **"Rally"** left in
  English; EN↔中 round-trips restore cleanly; a reproduced poisoned cache is discarded and the
  briefing/patterns render Chinese. `tsc --noEmit` clean.

**Mon Jul 13 — Session deletion:**
- ✅ **Method.** Delete episodic data only (observations, score_history, embeddings, session row).
  Scores are recalculated by reversing the EWMA: derive each session's implicit rating from
  consecutive score_history entries (`rating = (score − (1−α) × prev) / α`), then re-apply the
  ratings for remaining sessions from baseline (50), skipping the deleted one. No LLM calls needed —
  the math is deterministic.
- ✅ **Patterns/concepts kept, state transitions untouched.** Reversing state transitions is
  path-dependent and hard to get right (e.g., if an "improving" event is deleted, it's unclear
  whether a later "resolved" should revert to "active" or "resolving"). So patterns and concepts
  are left as-is — they will self-heal in future sessions.
- ✅ **Orphan cleanup.** Patterns with empty `evidence_json` AND `reinforced_count == 1` are
  deleted — they were introduced by the deleted session and never reinforced by any other session.
  Concepts with zero remaining member patterns are also removed. This is safe regardless of whether
  the session was the latest.
- ✅ **Trade-off.** Score recalculation is fully reversible (deterministic EWMA math). Pattern/concept
  state is NOT reversed — the cost is that stale states may linger temporarily, but they self-correct
  as new sessions are logged. The alternative (wipe-and-re-consolidate from scratch) was rejected
  because it's slow (LLM calls), non-deterministic, and loses all state-transition history.
- ✅ **UI.** Custom confirmation modal (replaced `window.confirm`) with a clear hint: "Scores will
  be recalculated. Pattern and concept states are preserved because state transitions are
  path-dependent and will self-heal in future sessions."

**Mon Jul 14 — Beta launch prep (font, access control, monitoring, product tour):**
Planned + executed via a spec → plan → task-by-task build (docs in `docs/superpowers/`).
- ✅ **Global font scaling.** UI type bumped ~15% for readability. First tried `font-size` on
  `body`, then a root `zoom` — both wrong (rem resolves against `<html>`; `zoom` double-counted
  the tour overlay's `getBoundingClientRect`, misaligning highlights). Final: scale the five
  fixed-`px` typography classes (+ mono chrome) by 1.15 to the spec's target sizes — text-only,
  no layout geometry touched.
- ✅ **Beta access control (invite codes).** New `invite_codes` table + `beta.py`: stdlib-HMAC
  signed cookie (no new dependency), atomic single-`UPDATE` code consumption, and an app-level
  `require_beta` FastAPI dependency that exact-matches its `/api` exemptions (only `/api/health`
  + `/api/invite/validate` + the SPA are open) so token-spending endpoints like `/api/health/mt`
  stay gated. **Feature-flagged off by default** (`BETA_GATE_ENABLED`) — dev and the full test
  suite are unaffected unless the flag is set. Frontend `InviteGate` screen detects a 403 on the
  initial data probe and unlocks on a valid code.
- ✅ **Daily token budget.** In-memory `TokenBudget` (calendar-day rollover) wired into the one
  LLM seam (`qwen.chat`/`vl_chat`) — an exhausted budget raises `BudgetExceededError` → HTTP 429;
  `GET /api/admin/usage` reports `{used, budget, date}`. Translation (`mt_translate`) is
  deliberately unmetered so an exhausted budget never breaks the zh UI toggle.
- ✅ **Feedback link.** Floating button, shown only when `VITE_FEEDBACK_URL` is set at build time.
- ✅ **Product tour.** Dependency-free 6-step guided overlay (`?` launch button, backdrop +
  highlight + tooltip, keyboard nav, `localStorage` "seen" flag). Steps narrate the 3-tier memory
  model and each UI section, and name Rally's **fast** (per-session extraction) vs **slow**
  (periodic concept clustering) memory across the Journal and Scouting Report steps. Positioning
  waits for the scroll to settle (rAF stability poll) then glides into place, so the card no
  longer chases the target.
- ✅ **Latent bug fixed en route.** `log_video_session` dispatched extraction to a background
  thread without committing the session row first — the thread's own connection couldn't see the
  uncommitted row (FK failure; status stranded at `pending`), masked in prod only by ~30 s VL
  latency. Committing before dispatch fixed it; the three stale video tests were updated to the
  async contract. **Full backend suite now 185 passed, 0 failed** (was 3 failing).
- ✅ **Maintainability.** Kept `app/` flat (a folder per concern would over-nest a 12-module app)
  and documented core vs. peripheral module roles in `app/__init__.py`, keeping the memory-agent
  core easy to find without moving files into the core's import path.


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
> production agent frameworks (nanobonotes and clips — the ground truth Rally never editsGt, Claude Code) — with a structured-ops reflection step
> so decay is mechanical, memory is replayable, and every briefing is traceable to the
> observations that produced it.


## My Scratchpad
TODO: 

~~0. Enhance accuracy of consolidation~~\
~~1. Loop prompting and real data test + video accuracy~~\

    ```
    We are almost finish the memory system building for this project and now step into the polishing result phase.

    I want you, considering youself as a senior full-stack engineer, great product
    manager and tennis enthuist to build a loop that can evaluate -> analyze ->
    polish -> evaluate the quality of our three-tier memory design.

    This should include:
    1. Using current real data from @data/seed_sessions.jsonl and leverage script
    @backend/scripts/seed_inspect.py to check on each intermediate result changing, such as how raw data becomes to observation, how obs becomes pattern, then pattern becomes concept, finally impact framework and dimension score.
    2. Generate more raw data that mock different kinds of tennis enthusit and different styles of making notes to test the generalization of the system.
    3. Question each single intermediate result whether it is reasonable, e.g. if the
    observation extracted is legit to split raw data to certain error_pattern, outcome,
    evidence_type, reccurence etc; if certain observation is legit to be assigned an existing pattern or created pattern; if a pattern is legit to be assgiend to certain concept; if the severity score changing is reasonable.

    If there's some section that seems off, dig into the reason behind and make good
    guess about which part should be attempted and may fix/improve the situation.
    The attempts you make include but not limited to: 1) user/system prompts
    changing, different model changing; 2)state transition method changing in fast
    loop and slow loop; 3) scorig computation changing among their sections; 4)
    current focus and briefing consideration etc.

    Write down your observation, reasoning process, attempts and the result. Your
    final attempt should clearly show improvement for the things that you try to
    resolve in either quantitative and qualitative way.

    Do not worry about video ingestion quality - we will make a separate polishing
    loop for it.

    Create a new branch for this polishing loop task.
    ```

~~2. Bilingual support~~\
~~3. Hint about about status def~~\
~~4. Delete obs - what needs to be deleted and the impact of anything related to score~~\
~~5. Deploy in product~~\
~~6. Add hint for some definitons in UI; font size;~~ video log styling\
7. Improve video clips observation quality、
   - problem: omni-plus too aggresive, qwen3-vl-235b too conservative, qwen3-vl-plus quality is the worst. omni-plus still shows inaccuracy (基本的正反手还会弄错，比如demo_2的6-8 sec) and unstable even w tempature=0.1\
   - "neutral" type becomes new patten is not what we want
8. Improve translation quality\
9. Beta version publish prep\
  - UI enhance, e.g. video observation
  - product tour & feedback collection
  - beta user invitation code & cost monitoring