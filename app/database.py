from __future__ import annotations

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import get_settings

settings = get_settings()

connect_args: dict = {}
engine_kwargs: dict = {"pool_pre_ping": True}

if settings.database_url.startswith("sqlite"):
    connect_args["check_same_thread"] = False
else:
    engine_kwargs["pool_recycle"] = 300

engine = create_engine(
    settings.database_url,
    connect_args=connect_args,
    **engine_kwargs,
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    pass


def init_db() -> None:
    """Create tables and apply idempotent v2.0 HLC/behavioral column migrations."""
    from . import models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    _upgrade_v2_columns_if_needed()


def _upgrade_v2_columns_if_needed() -> None:
    inspector = inspect(engine)
    is_pg = not settings.database_url.startswith("sqlite")
    ts_type = "TIMESTAMPTZ" if is_pg else "DATETIME"
    bigint_type = "BIGINT" if is_pg else "INTEGER"

    migrations: dict[str, list[tuple[str, str]]] = {
        "users": [
            ("next_sync_seq", f"{bigint_type} NOT NULL DEFAULT 1"),
            ("reset_token_hash", "VARCHAR(255)"),
            ("reset_token_expires_at", ts_type),
        ],
        "habits": [
            ("quit_started_at", ts_type),
            ("last_slip_at", ts_type),
            ("streak_shields", "INTEGER NOT NULL DEFAULT 0"),
            ("last_shield_milestone", "INTEGER NOT NULL DEFAULT 0"),
            ("paused_until", "VARCHAR(10)"),
            ("health_metric", "VARCHAR(48)"),
            ("sync_seq", f"{bigint_type} NOT NULL DEFAULT 0"),
        ],
        "habit_entries": [
            ("entry_kind", "VARCHAR(16) NOT NULL DEFAULT 'progress'"),
            ("trigger_tag", "VARCHAR(32)"),
            ("deleted_at", ts_type),
            ("sync_seq", f"{bigint_type} NOT NULL DEFAULT 0"),
        ],
    }

    existing_tables = set(inspector.get_table_names())
    with engine.begin() as conn:
        for table_name, cols in migrations.items():
            if table_name not in existing_tables:
                continue
            present = {c["name"] for c in inspector.get_columns(table_name)}
            for col_name, col_ddl in cols:
                if col_name not in present:
                    conn.execute(
                        text(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_ddl}")
                    )
        if "habits" in existing_tables:
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_habits_user_seq ON habits (user_id, sync_seq)"
                )
            )
        if "habit_entries" in existing_tables:
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_entries_user_seq ON habit_entries (user_id, sync_seq)"
                )
            )
