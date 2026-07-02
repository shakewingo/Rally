# Rally — AI Tennis Memory Coach

> Working name; the product is a memory-first AI coach that accumulates a model of *your*
> tennis game across sessions and gets sharper every time you play.

**Hackathon:** Qwen Cloud Global AI Hackathon · **Track:** MemoryAgent · **Team:** solo
**Build ends:** Jul 8, 2026 · **Submit:** Jul 9, 2026 · **Today:** Jul 2, 2026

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

### Data shapes

- `Observation` = `{ stroke, situation, outcome, error_pattern, confidence, source_ref }`
  — the normalized unit every ingestor emits.
- **Episodic** = append-only raw session entries (the note/clip + its observations).
- **Semantic** = consolidated player patterns ("backhand slice floats long under pressure"),
  each with a strength that **decays** unless reinforced by new episodes.
- **Derived state** = per-dimension score (forehand, backhand, slice, volley, serve,
  competition) via a rolling/EWMA update, plus an overall score and the current focus.

The consolidation + decay loop is the mechanic the MemoryAgent track asks for: the agent
becomes *more accurate across sessions* as patterns strengthen and noise fades.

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
| 7 | Thu Jul 9 | **Submit** — record ≤5-min demo, build PPT, write project description + finalize docs, submit on Devpost | Devpost submission complete |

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

## 7. Deliverables checklist (Devpost)

- [ ] GitHub repo (public), README with architecture + run instructions
- [ ] Demo video, ≤5 min (script the session-1-vs-session-8 arc)
- [ ] Presentation PPT
- [ ] Project description
- [ ] Deployed on Alibaba Cloud, reachable during judging
- [ ] Uses Qwen Cloud API (documented which models, where)

## 8. Risks & mitigations

- **Alibaba deploy eats the final day** → prove the deploy pipeline on Day 0, not Day 7.
- **Memory looks thin in the demo** → seed 8–10 realistic sessions so patterns are mature.
- **Video scope creep** → hard cut-line at Day 5; text-only is the real deliverable.
- **Qwen-VL over-promises** → frame video as *qualitative* observation, never biomechanics.
- **$40 token budget** → default to `qwen-plus`, cache extractions, avoid re-consolidating
  unchanged history.
- **Solo bandwidth** → every checkpoint leaves a shippable text-only build; scope shrinks
  gracefully, never breaks.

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
   consolidation run (input observations; patterns created/strengthened/decayed) to a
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
