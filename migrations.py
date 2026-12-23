"""Lightweight, idempotent SQLAlchemy schema migration runner.

Tracks applied versions in ``schema_migrations`` so existing SQLite or
PostgreSQL databases can be upgraded safely without losing data.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable

from sqlalchemy import Engine, MetaData, inspect, text


MigrationFn = Callable[[Engine, MetaData | None], None]


def _ensure_migrations_table(engine: Engine) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                "version VARCHAR(64) PRIMARY KEY, "
                "applied_at VARCHAR(64) NOT NULL)"
            )
        )


def _applied_versions(engine: Engine) -> set[str]:
    _ensure_migrations_table(engine)
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT version FROM schema_migrations")).fetchall()
    return {row[0] for row in rows}


def _migration_0001_initial(engine: Engine, base_metadata: MetaData | None) -> None:
    if base_metadata is not None:
        base_metadata.create_all(engine)


def _migration_0002_reversals_and_durable_jobs(engine: Engine, base_metadata: MetaData | None) -> None:
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    if "entries" in tables:
        columns = {col["name"] for col in inspector.get_columns("entries")}
        if "reversed_entry_id" not in columns:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE entries ADD COLUMN reversed_entry_id INTEGER REFERENCES entries(id)"))
        indexes = {idx["name"] for idx in inspector.get_indexes("entries")}
        if "ix_entries_reversed_entry_id" not in indexes:
            with engine.begin() as conn:
                conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_entries_reversed_entry_id ON entries (reversed_entry_id)"))
    if base_metadata is not None:
        base_metadata.create_all(engine)


MIGRATIONS: list[tuple[str, MigrationFn]] = [
    ("0001_initial", _migration_0001_initial),
    ("0002_reversals_and_durable_jobs", _migration_0002_reversals_and_durable_jobs),
]


def run_migrations(engine: Engine, base_metadata: MetaData | None = None) -> list[str]:
    """Apply any pending migrations in order and return their version names."""
    applied = _applied_versions(engine)
    newly_applied: list[str] = []
    for version, fn in MIGRATIONS:
        if version in applied:
            continue
        fn(engine, base_metadata)
        with engine.begin() as conn:
            conn.execute(
                text("INSERT INTO schema_migrations (version, applied_at) VALUES (:v, :ts)"),
                {"v": version, "ts": datetime.now(timezone.utc).isoformat()},
            )
        newly_applied.append(version)
    return newly_applied


def migration_status(engine: Engine) -> list[dict[str, str | bool]]:
    """Return all known migrations and whether each has been applied."""
    applied = _applied_versions(engine)
    return [{"version": version, "applied": version in applied} for version, _ in MIGRATIONS]


if __name__ == "__main__":
    import sys
    import main

    cmd = sys.argv[1] if len(sys.argv) > 1 else "upgrade"
    if cmd == "status":
        for item in migration_status(main.engine):
            mark = "applied" if item["applied"] else "pending"
            print(f"{item['version']}: {mark}")
    elif cmd == "upgrade":
        applied = run_migrations(main.engine, main.Base.metadata)
        print("Applied:", applied or "none (up to date)")
    else:
        raise SystemExit(f"Unknown command: {cmd}. Use 'upgrade' or 'status'.")
