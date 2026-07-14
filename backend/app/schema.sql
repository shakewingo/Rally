-- Rally memory schema (SQLite).
--
-- Design invariants (PLAN.md §9, borrowed from nanobot):
--   1. `sessions` + `observations` are APPEND-ONLY episodic truth — never mutated by
--      consolidation or decay. Semantic patterns and scores are derived views that can be
--      wiped and re-derived from episodes at any time.
--   2. Consolidation is cursor-based: each run consumes only sessions with
--      id > meta['consolidation_cursor'], then advances the cursor. O(new data), idempotent.
--   3. Every consolidation run is logged to `consolidation_runs` — this powers the memory
--      timeline UI and makes every briefing traceable to the observations behind it.

PRAGMA journal_mode = WAL;

-- ============ Tier 1: episodic (append-only truth) ============

CREATE TABLE IF NOT EXISTS sessions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    played_at   TEXT,                          -- when the tennis session happened (user-supplied)
    source      TEXT NOT NULL DEFAULT 'text',  -- 'text' | 'video' (stretch)
    raw_note    TEXT NOT NULL,                 -- the user's note, verbatim; never lost
    media_ref   TEXT,                          -- OSS URL for video (stretch)
    ingest_model TEXT,                         -- model that produced this session's observations;
                                               -- enables future re-ingestion with a stronger model
    status      TEXT NOT NULL DEFAULT 'pending', -- 'pending' | 'ingested' | 'failed' (raw kept for retry)
    error       TEXT
);

CREATE TABLE IF NOT EXISTS observations (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id    INTEGER NOT NULL REFERENCES sessions(id),
    stroke        TEXT NOT NULL,               -- forehand | backhand | slice | volley | serve | competition | general
    situation     TEXT,                        -- e.g. "under pressure", "deep ball", "second serve"
    outcome       TEXT,                        -- what happened
    error_pattern TEXT,                        -- recurring mistake, if any
    confidence    REAL NOT NULL DEFAULT 0.5,   -- extractor's confidence 0..1
    source_ref    TEXT,                        -- pointer into the note/clip this came from
    evidence_type TEXT NOT NULL DEFAULT 'neutral',  -- issue|improvement|reminder|neutral (§3)
    recurrence_marker INTEGER NOT NULL DEFAULT 0,   -- note frames it as a return/regression
    intensity     TEXT NOT NULL DEFAULT 'low'       -- low|high tone severity
);
CREATE INDEX IF NOT EXISTS idx_observations_session ON observations(session_id);

-- ============ Tier 2: semantic (consolidated patterns; derived, mutable) ============

CREATE TABLE IF NOT EXISTS patterns (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    statement          TEXT NOT NULL,          -- plain English, shown verbatim in UI
    dimension          TEXT NOT NULL,          -- forehand | backhand | slice | volley | serve | competition | general
    severity           REAL NOT NULL DEFAULT 0.5,  -- decays unless reinforced
    reinforced_count   INTEGER NOT NULL DEFAULT 1,
    evidence_json      TEXT NOT NULL DEFAULT '[]', -- sessions.id list supporting this pattern ("seen 4x" UI)
    created_at         TEXT NOT NULL DEFAULT (datetime('now')),
    last_reinforced_at TEXT NOT NULL DEFAULT (datetime('now')),
    status             TEXT NOT NULL DEFAULT 'active',  -- active | resolving | resolved | faded (§5.1)
    last_change        TEXT,            -- latest run's event: new|reinforced|improving|resolved|relapsed|reactivated|fading|faded
    concept_id         INTEGER,         -- framework-axis membership (Phase 3); NULL until clustered
    improvement_count  INTEGER NOT NULL DEFAULT 0,   -- improvement observations toward resolved (gate K)
    relapse_count      INTEGER NOT NULL DEFAULT 0,   -- times a resolved/faded weakness came back
    runs_since_last_issue INTEGER NOT NULL DEFAULT 0 -- runs with no fresh issue (drives reminder-fade + silent-resolve)
);

-- ============ Tier 2.5: concepts (emergent framework-axis nodes; derived) ============
-- Patterns (mechanism instances) cluster into concepts, each docked to one of the fixed
-- FRAMEWORKS (§4, §6). Concept severity/valence are aggregated from member patterns; the
-- concept graph is a derived view over patterns and can be wiped + re-derived at any time.

CREATE TABLE IF NOT EXISTS concepts (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    label         TEXT NOT NULL,                  -- slug, e.g. 'core_engagement'
    framework     TEXT NOT NULL,                  -- one of the fixed FRAMEWORKS
    severity      REAL NOT NULL DEFAULT 0.5,     -- mean of member pattern severities (resolved→0)
    last_change   TEXT,                           -- latest concept run's event: new | assigned
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Framework health trend: one snapshot per framework per slow (concept) run.
CREATE TABLE IF NOT EXISTS framework_score_history (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    framework  TEXT NOT NULL,
    health     REAL NOT NULL,                     -- 0..100, 100 = no live weakness
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- ============ Tier 3: derived state (recomputable) ============

CREATE TABLE IF NOT EXISTS dimension_scores (
    dimension  TEXT PRIMARY KEY,               -- forehand | backhand | slice | volley | serve | competition
    score      REAL NOT NULL DEFAULT 50,       -- 0..100, EWMA-updated per session
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS score_history (                -- feeds the trend charts
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL REFERENCES sessions(id),
    dimension  TEXT NOT NULL,
    score      REAL NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- ============ Retrieval ============

CREATE TABLE IF NOT EXISTS embeddings (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    kind    TEXT NOT NULL,                     -- 'session' | 'pattern'
    ref_id  INTEGER NOT NULL,                  -- sessions.id or patterns.id
    dim     INTEGER NOT NULL,
    vector  BLOB NOT NULL,                     -- float32 array; cosine search in-process
    UNIQUE (kind, ref_id)
);

-- ============ Output ============

CREATE TABLE IF NOT EXISTS briefings (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at   TEXT NOT NULL DEFAULT (datetime('now')),
    content      TEXT NOT NULL,
    context_json TEXT NOT NULL DEFAULT '{}'   -- pattern/session ids used → traceability
);

-- ============ Memory-loop bookkeeping (nanobot-style) ============

CREATE TABLE IF NOT EXISTS consolidation_runs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at   TEXT NOT NULL DEFAULT (datetime('now')),
    cursor_start INTEGER NOT NULL,             -- sessions.id range consumed: (cursor_start, cursor_end]
    cursor_end   INTEGER NOT NULL,
    ops_json     TEXT NOT NULL DEFAULT '{}',   -- {new_pattern:[], strengthen:[], decay:[]} as applied
    status       TEXT NOT NULL DEFAULT 'ok',   -- 'ok' | 'failed'
    error        TEXT
);

-- Slow-loop provenance: every concept-consolidation run is logged (§6.1). Replaying
-- concept_runs from empty reproduces the concept graph — auditable, replayable, zero loss.
CREATE TABLE IF NOT EXISTS concept_runs (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at       TEXT NOT NULL DEFAULT (datetime('now')),
    patterns_scanned INTEGER NOT NULL DEFAULT 0,
    ops_json         TEXT NOT NULL DEFAULT '{}',  -- {assign:[], new_concept:[]} as applied
    status           TEXT NOT NULL DEFAULT 'ok',  -- 'ok' | 'failed'
    error            TEXT
);

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
INSERT OR IGNORE INTO meta (key, value) VALUES ('consolidation_cursor', '0');
INSERT OR IGNORE INTO meta (key, value) VALUES ('concept_cursor', '0');

-- Seed the six fixed dimensions so the dashboard renders from day one.
INSERT OR IGNORE INTO dimension_scores (dimension) VALUES
    ('forehand'), ('backhand'), ('slice'), ('volley'), ('serve'), ('competition');

-- ============ Beta access control (invite codes) ============
-- Pre-generated codes, inserted manually. No admin UI. A signed cookie
-- (see app/beta.py) carries proof-of-entry after a successful validation.
CREATE TABLE IF NOT EXISTS invite_codes (
    code       TEXT PRIMARY KEY,               -- e.g. 'RALLY-BETA-A1B2C3D4'
    max_uses   INTEGER NOT NULL DEFAULT 1,
    used       INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
