## Inspiration

As a tennis enthusiast, I've found tennis is probably one of the hardest sports to learn — it
demands a long-term commitment to practice, reflect, and work through issues that keep coming
back. I've been taking scratch notes during my lessons to capture what I learned and remind
myself of ongoing issues, but I kept wishing for an automatic memory system that could extract
and analyze my focus and direction at a higher level — the bigger picture I couldn't easily see
myself. The apps on the market today, SwingVision for example, focus on analyzing a player's
performance through statistics — speed, landing spots, faults — but none of them track or
analyze performance in stroke mechanics across sessions. That gap is where Rally's inspiration
comes from.

As for fitting the Qwen Cloud Global AI Hackathon's tracks: the system I'm building is
relatively light, so it doesn't necessarily need multi-agent collaboration — but it does need
efficient information consolidation, critical memory retrieval, and a timely-forgetting
mechanism for outdated information, in order to behave like a real coach. That's why I chose
the MemoryAgent track for this project.


## What it does

Rally is a memory-first AI tennis coach. After a session you drop a note — text now, or a short
video clip — and Rally:

1. **Extracts** structured observations from it with Qwen (stroke, situation, outcome, error
   pattern, and — the key fix — a *valence* label: is this line reporting an issue, an
   improvement, a reminder, or nothing).
2. **Consolidates** those observations into memory on two timescales. A fast, per-session loop
   turns observations into narrow, plain-English **patterns** ("left shoulder drops from its
   braced position") via LLM with a deterministic rule-based state transition machine. 
   A slower loop clusters related patterns into emergent **concepts** docked to one of five fixed 
   **frameworks** (trunk stability, kinetic chain, footwork, contact/timing, serve mechanics) — 
   the durable, cross-stroke limiters a narrow pattern can't see on its own.
3. **Scores** six stroke dimensions (forehand, backhand, slice, volley, serve, competition) via
   an EWMA that blends the session's implicit rating with prior scores, and derives a
   dual-axis **focus** (weakest stroke + lowest-health framework).
4. **Briefs** you before your next session: one Qwen call reasons over a bounded ~2k-token
   memory packet (top patterns, framework health, score deltas, focus) to
   write advice that's specific to *your* game.
5. **Shows its work** on one dashboard: a score radar with deltas, a weekly streak, a framework
   panel showing each concept and its current state, a "Scout Report" of patterns tagged by
   lifecycle (new / reinforced / fading / resolved / relapsed), and a "Journal" where every
   logged session carries the memory diff it produced ("Rally updated its notes — 2 new · 1
   reinforced · 1 fading").

## How I built it

**Scope and implementation:** The entire development cycle — brainstorming, scoping, design,
and implementation — leaned heavily on Claude Code. I built in stopping points after each
phase to evaluate the results, challenge the logic for legitimacy, feed back my own usage
experience, and refactor code to avoid over-engineering.

**Backend:** Python 3.12 + FastAPI, SQLite for everything (episodic sessions, patterns,
concepts, dimension scores, consolidation run logs). One `MemoryAgent` facade
([backend/app/agent.py](backend/app/agent.py)) composes an append-only `EpisodicStore` and a
`Consolidator` that owns the fast and slower loops; `main.py` only talks to that one object.

**Models (Qwen Cloud API):** `qwen3.7-plus` for extraction, consolidation, and briefing
generation; a family of Qwen multimodal models for video-clip observation extraction;
`qwen-mt-plus` for UI translation.

**Memory mechanics, precisely:** A hybrid strategy draws a clear boundary between what the LLM
does and what rule-based code does, to keep consolidation accurate and auditable. The LLM's job
is to extract evidence as observations, then *connect* them to existing/new patterns or
*cluster* them into existing/new concepts. From there, every state transition runs in
deterministic code — for example, `issue` reinforces (`severity += 0.3×(1−severity)`, relapse if
the note self-reports recurrence or the pattern was resolved/faded); `improvement` needs two
consecutive confirmations plus two silent runs to flip to `resolved`; unmentioned patterns decay
×0.85 per run and fade below a 0.25 floor. Every run stamps a `last_change` event that doubles
as the Scout Report tag and the diff banner. All constants live in one tunable block in
[backend/app/config.py](backend/app/config.py).

**Frontend:** React 19 + Vite + Tailwind + Recharts, warm-paper aesthetic (Instrument Sans +
IBM Plex Mono). Bilingual support is two layers behind one `t()`/`lang` hook: a static dictionary
for fixed UI chrome (instant) and a Qwen-MT proxy for free-form AI prose (briefing text, pattern
statements), chunked and cached in localStorage so the toggle doesn't freeze the page.

**Deploy:** a single Alibaba Cloud ECS instance. The frontend is built locally and rsynced; one
`uvicorn` process serves both the API and the built React app, so the server only needs `uv`, no
Node. Video clips go to Alibaba OSS with public-read ACLs so the Journal can play them inline
with no token dance.

**Process:** TDD throughout (mock only at the `qwen.chat`/`vl_chat` model boundary; a `live`
pytest marker for real API smoke tests) — the backend suite grew from 16 tests on Day 1 to 185+
by the end. I also built a standalone evaluation harness (`backend/scripts/seed_inspect.py` +
a `polish` CLI) that replays real seed data through the pipeline, uses a *stronger* model
as a judge over each tier's output, and produces before/after diffs — that's how the memory
redesign and the video-model comparison were actually validated, not just eyeballed.

## Challenges I ran into and how I got through them

- **Redesigning memory: from a flat two-tier pipeline to a self-reorganizing three-tier one.**
  My first design was two tiers: observation → pattern → derived state, with a single LLM call
  responsible for both assigning an observation to a pattern *and* judging that pattern's state
  transition. In practice, pattern states were judged badly, and patterns multiplied fast
  without ever abstracting — there was no way to see the bigger picture. Two root causes stood
  out. First, observations carried no signal for *why* a line was said — a note like "Keep the
  core engaged" (a reminder) and "Core is lacking engagement" (an issue) should map to the same
  pattern but obviously imply different states, and there was no field to tell them apart.
  Second, pattern assignment and state transition are different kinds of work bundled into one
  LLM call — assignment is a semantic task the LLM is genuinely good at, but state transition
  needs to be deterministic and auditable, which a single LLM call isn't. The fix was structural
  on both fronts: observations now carry `evidence_type` (issue / improvement / reminder /
  neutral), a recurrence marker, and an intensity signal, classified where the full note is
  still visible; and state transitions moved entirely out of the LLM into a rule-based state
  machine, so the LLM's job shrank to *connecting* observations to patterns while code decides
  what that connection means. On top of that, I added a third tier — a slower consolidation loop,
  run every few sessions, that clusters related patterns into higher-level **concepts** docked
  to one of five fixed frameworks, giving the system genuine abstraction it didn't have before
  (e.g. shoulder-stability surfacing as a shared limiter across forehand, backhand, *and* serve —
  something no single narrow pattern could show). This redesign took longer than anything else
  in the build, but it's the single change that made memory behave sensibly.
- **Reversible deletion without reversible state.** Deleting a session needs to undo its effects
  everywhere it touched memory. Dimension scores are the easy part — reversing the EWMA math is
  exact, so those recompute correctly with no loss. Pattern and concept lifecycle states are the
  hard part, because their transitions are path-dependent: e.g. `active → improving → improving
  → resolved`, where "resolved" only fires after two consecutive improvement confirmations.
  Delete the middle `improving` event and "resolved" no longer logically follows — but the only
  fully correct fix is a total re-consolidation of everything after the deletion point, which
  means new LLM calls, non-determinism, and real cost on every single deletion. The trade-off I
  landed on: reverse only what's cheaply and exactly reversible (the score math), and leave
  pattern/concept lifecycle states untouched, trusting them to self-heal as future sessions get
  consolidated — I do still clean up what's safe regardless, removing patterns introduced solely
  by the deleted session (empty evidence, reinforced exactly once) and concepts left with zero
  member patterns. The impact: scores are always exactly correct after a deletion, but a
  pattern/concept state can be briefly stale until the next session runs — a deliberate trade of
  short-lived staleness for avoiding an expensive, non-deterministic full rebuild.
- **Bilingual support that doesn't read like a translation.** A toggled EN/中 UI is easy to fake
  with any machine translation API, but tennis coaching has its own vocabulary and tone, and
  generic MT tends to flatten both — mistranslating domain terms or landing stiff and robotic.
  Rather than build against the free Alibaba MT SDK, I called a fine-tuned Qwen MT model
  instead, so terminology stays consistent and sentences read naturally within the coaching
  domain rather than like machine output.
- **Observation quality is still limited for sports video.** Even with a top-tier multimodal
  model (`qwen3.5-omni-plus`) and temperature pinned low, I still see clear judgment errors —
  forehand and backhand getting swapped on some clips — and unstable output across visually
  similar clips. My best guess is this comes from two compounding gaps: sports video needs a
  high frame-sampling rate to capture fast, discriminating motion, but current multimodal models
  process video slowly and can't sustain that rate cheaply; and the model has no real
  kinematic/biomechanical grounding to fall back on when frames alone are ambiguous. This is
  flagged as open — it needs more research, not a fix I've already found.
- **Building a standalone eval harness to actually measure quality.** Beyond the pytest suite
  (see [backend/tests/README.md](backend/tests/README.md) — TDD throughout, the LLM mocked only
  at the `qwen.chat`/`vl_chat` boundary, a `live` marker for real API smoke tests), I built a
  separate harness that replays real seed data through the full pipeline and uses a stronger
  model as a judge over each tier's output. It automated a loop of prompt tweak → evaluate →
  compare, which is what actually surfaced and diagnosed differences between candidate models
  and caught the video-extraction instability described abov.
- **Fast development cycle.** Thanks to today's AI tooling, I was able to build this from
  scratch and ship a first public beta solo, in two weeks.

## What I learned

- **Be clear about boundaries between LLM and rule-based coding.** LLMs are good at semantic
  understanding, but an efficient system should still lean on clear, deterministic rules to
  govern how data transitions into its desired shape.
- **Retrieval strategy should vary depending on the core of the product.** I expected to need
  embeddings for briefing context by default, but a small, structured SQL packet over
  already-organized memory could beat vector search on both cost and interpretability at this problem
  size. 


