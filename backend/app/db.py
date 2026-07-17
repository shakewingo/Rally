"""SQLite access.

Two tiers of database: one global **control DB** (`config.DB_PATH`) holding
only `invite_codes`, and one **per-user data DB** per redeemed invite code
(`config.DATA_DIR/rally_<user_id>.db`) holding everything else — sessions,
patterns, concepts, scores, the consolidation cursor. `user_id` is the invite
code itself (see `beta.get_current_user_id`, wired into `get_db` by a later
task); there is no separate `users` table.
"""

import re
import sqlite3
from pathlib import Path

from . import config
from .models import Change

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"
CONTROL_SCHEMA_PATH = Path(__file__).resolve().parent / "control_schema.sql"

# Pre-enum name for what is now Change.FADING; only legacy rows still carry it.
_RETIRED_CHANGE_LABEL = "decayed"

_UNSAFE_USER_ID_CHARS = re.compile(r"[^A-Za-z0-9_-]")


def user_db_path(user_id: str) -> Path:
    """Path to `user_id`'s data DB. Characters outside [A-Za-z0-9_-] are
    replaced with '_' so a user_id can never point outside DATA_DIR."""
    slug = _UNSAFE_USER_ID_CHARS.sub("_", user_id)
    return config.DATA_DIR / f"rally_{slug}.db"


def connect(user_id: str) -> sqlite3.Connection:
    # check_same_thread=False: FastAPI enters the get_db dependency and runs the
    # endpoint in potentially different threadpool threads. Each connection is
    # still request-scoped and used sequentially, so this is safe.
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(user_db_path(user_id), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def connect_control() -> sqlite3.Connection:
    conn = sqlite3.connect(config.DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(user_id: str) -> None:
    """Create the schema and backfill columns added to it after first run, for
    `user_id`'s data DB.

    `CREATE TABLE IF NOT EXISTS` never alters an existing table, so a DB created
    against an older schema keeps its old shape. After (re)running the schema we
    reconcile each table against the canonical schema and ADD COLUMN any that are
    missing — an idempotent migration that keeps existing data.
    """
    conn = connect(user_id)
    try:
        schema = SCHEMA_PATH.read_text()
        conn.executescript(schema)
        _add_missing_columns(conn, schema)
        _migrate_data(conn)
        conn.commit()
    finally:
        conn.close()


def init_control_db() -> None:
    """Create the control DB (`invite_codes` only). Idempotent."""
    conn = connect_control()
    try:
        conn.executescript(CONTROL_SCHEMA_PATH.read_text())
        conn.commit()
    finally:
        conn.close()


def _add_missing_columns(conn: sqlite3.Connection, schema: str) -> None:
    # Canonical column set per table, read from a throwaway DB built from the
    # same schema — avoids brittle SQL parsing and stays correct as schema grows.
    reference = sqlite3.connect(":memory:")
    try:
        reference.executescript(schema)
        for (table,) in reference.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall():
            want = {r[1]: r for r in reference.execute(f"PRAGMA table_info({table})")}
            have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
            for name, (_cid, _name, ctype, notnull, default, _pk) in want.items():
                if name in have:
                    continue
                decl = f'"{name}" {ctype}'
                if default is not None and "(" not in str(default):
                    decl += f" DEFAULT {default}"  # constant default
                elif default is None and notnull:
                    decl += " NOT NULL DEFAULT ''"  # ADD COLUMN NOT NULL needs a default
                # A non-constant default (e.g. datetime('now')) is illegal in
                # ADD COLUMN, so such a column is added nullable without it. In
                # practice these columns (timestamps) predate any migration.
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {decl}")
    finally:
        reference.close()


def _migrate_data(conn: sqlite3.Connection) -> None:
    """Idempotent data migrations that schema-level reconciliation can't express."""
    # 2026-07-07: rename the retired 'decayed' event label to Change.FADING everywhere.
    conn.execute(
        "UPDATE patterns SET last_change=? WHERE last_change=?",
        (Change.FADING, _RETIRED_CHANGE_LABEL),
    )
    # consolidation_runs.ops_json carries diff keys; patch {decayed: N} → {fading: N}.
    for run_id, ops in conn.execute(
        "SELECT id, ops_json FROM consolidation_runs WHERE ops_json LIKE ?",
        (f"%{_RETIRED_CHANGE_LABEL}%",),
    ):
        updated = ops.replace(f'"{_RETIRED_CHANGE_LABEL}"', f'"{Change.FADING}"')
        conn.execute("UPDATE consolidation_runs SET ops_json=? WHERE id=?", (updated, run_id))
    # 2026-07-08: 'strength' renamed to 'severity'. Backfill the new column from the old
    # one ONCE on a pre-rename DB (guarded by a meta flag so later app-written severities
    # are never re-clobbered by the now-stale 'strength' column, which is left in place).
    if not conn.execute("SELECT 1 FROM meta WHERE key='severity_migrated'").fetchone():
        for table in ("patterns", "concepts"):
            cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
            if "strength" in cols and "severity" in cols:
                conn.execute(f"UPDATE {table} SET severity = strength")
        conn.execute("INSERT OR IGNORE INTO meta (key, value) VALUES ('severity_migrated', '1')")


# Per-process cache of data-DB paths whose schema has already been applied this
# run, so a normal request doesn't re-scan every table on every call. Keyed by
# resolved path (not user_id) so it can't go stale across a changed DATA_DIR
# (e.g. between test runs that each use a fresh tmp_path).
_initialized_paths: set[Path] = set()


def get_db(user_id: str = config.DEV_USER_ID):
    """Yields a connection to `user_id`'s data DB, creating and migrating its
    schema on first sight this process.

    The default here is a plain constant, not yet a live FastAPI dependency:
    `beta.get_current_user_id` (added in a later task) doesn't exist when this
    module is first written, and a `Depends(...)` default is evaluated at
    `def` time, so wiring it here would break on import. main.py's task swaps
    this default for `Depends(beta.get_current_user_id)` once that function
    exists, so the per-request cookie resolves the real user_id.
    """
    path = user_db_path(user_id)
    if path not in _initialized_paths:
        init_db(user_id)
        _initialized_paths.add(path)
    conn = connect(user_id)
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def get_control_db():
    """FastAPI dependency: yields a connection to the control DB (invite_codes)."""
    conn = connect_control()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()
