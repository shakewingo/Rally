-- Rally control DB (SQLite): invite codes only. Global across all users — see
-- app/schema.sql for the per-user data DB (sessions, patterns, scores, ...).
--
-- Pre-generated codes, inserted manually. No admin UI. A signed cookie
-- (see app/beta.py) carries proof-of-entry after a successful validation; the
-- code itself doubles as the per-user data DB's identity (app/db.py).

PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS invite_codes (
    code       TEXT PRIMARY KEY,               -- e.g. 'RALLY-BETA-A1B2C3D4'
    max_uses   INTEGER NOT NULL DEFAULT 1,
    used       INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
