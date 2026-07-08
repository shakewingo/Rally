"""SQLite access. One connection per request via `get_db`; schema applied on startup."""

import sqlite3
from pathlib import Path

from . import config
from .models import Change

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"

# Pre-enum name for what is now Change.FADING; only legacy rows still carry it.
_RETIRED_CHANGE_LABEL = "decayed"


def connect() -> sqlite3.Connection:
    # check_same_thread=False: FastAPI enters the get_db dependency and runs the
    # endpoint in potentially different threadpool threads. Each connection is
    # still request-scoped and used sequentially, so this is safe.
    conn = sqlite3.connect(config.DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    """Create the schema and backfill columns added to it after first run.

    `CREATE TABLE IF NOT EXISTS` never alters an existing table, so a DB created
    against an older schema keeps its old shape. After (re)running the schema we
    reconcile each table against the canonical schema and ADD COLUMN any that are
    missing — an idempotent migration that keeps existing data.
    """
    conn = connect()
    try:
        schema = SCHEMA_PATH.read_text()
        conn.executescript(schema)
        _add_missing_columns(conn, schema)
        _migrate_data(conn)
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


def get_db():
    """FastAPI dependency."""
    conn = connect()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()
