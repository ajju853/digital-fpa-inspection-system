"""Alembic-only schema management (Ajju hardening item 7).

The application must never create/alter tables implicitly at startup:
schema changes ship as Alembic migrations and are applied explicitly
(``alembic upgrade head``, which the Docker image already runs before
uvicorn). Startup therefore *verifies* the database is stamped at the
Alembic head revision(s) and refuses to boot otherwise, instead of the
old unconditional ``Base.metadata.create_all`` which silently masked
missing migrations and drifted from the migration history.

The single escape hatch is ``AUTO_CREATE_SCHEMA=1`` for local dev/tests
on a throwaway database; it is refused in production.
"""
import logging
import os

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text

logger = logging.getLogger(__name__)

_BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_ALEMBIC_INI = os.path.join(_BACKEND_DIR, "alembic.ini")
_ALEMBIC_DIR = os.path.join(_BACKEND_DIR, "alembic")

_UPGRADE_HINT = ("run `cd backend && PYTHONPATH=. alembic upgrade head` "
                 "with DATABASE_URL pointing at this database, then start "
                 "the API again")


def alembic_config(database_url=None) -> Config:
    """Alembic config anchored to this repo, independent of the CWD."""
    cfg = Config(_ALEMBIC_INI)
    cfg.set_main_option("script_location", _ALEMBIC_DIR)
    if database_url:
        # ConfigParser interpolation: literal % must be escaped.
        cfg.set_main_option("sqlalchemy.url",
                            database_url.replace("%", "%%"))
        # An explicitly passed URL must win over any ambient DATABASE_URL
        # in alembic/env.py (e.g. tests/demo pointing at a scratch DB
        # while the process env names a different database).
        cfg.attributes["explicit_database_url"] = True
    return cfg


def script_heads() -> set:
    """Head revision(s) declared by the migration scripts in this repo."""
    return set(ScriptDirectory.from_config(alembic_config()).get_heads())


def current_revisions(bind):
    """Revisions stamped in the DB's alembic_version table.

    Returns ``None`` when the table does not exist (never migrated),
    otherwise the set of stamped revisions (possibly empty).
    """
    with bind.connect() as conn:
        if not inspect(conn).has_table("alembic_version"):
            return None
        rows = conn.execute(
            text("SELECT version_num FROM alembic_version")).fetchall()
    return {row[0] for row in rows}


def verify_schema_at_head(bind) -> set:
    """Raise RuntimeError unless the DB is exactly at the Alembic head(s)."""
    heads = script_heads()
    current = current_revisions(bind)
    if current is None:
        raise RuntimeError(
            "Database schema is not under Alembic control (no "
            "alembic_version table): refusing to start rather than "
            f"creating tables implicitly. To fix: {_UPGRADE_HINT}. "
            "(Local dev/tests only: AUTO_CREATE_SCHEMA=1 creates the "
            "schema directly; it is forbidden in production.)")
    if current != heads:
        raise RuntimeError(
            "Database schema is not at the Alembic head "
            f"(database revision(s): {sorted(current) or 'none'}, "
            f"expected head(s): {sorted(heads)}): refusing to start on "
            f"a missing/behind/unknown schema. To fix: {_UPGRADE_HINT}.")
    return current


def ensure_schema(bind, settings, metadata) -> str:
    """Startup schema gate. Returns how the schema was established.

    Dev/test flag on (non-production only): create tables from metadata.
    Otherwise: verify Alembic head, creating nothing.
    """
    if settings.auto_create_schema:
        if settings.is_production:
            raise RuntimeError(
                "AUTO_CREATE_SCHEMA must not be enabled in production; "
                f"schema is managed by Alembic only: {_UPGRADE_HINT}.")
        logger.warning(
            "AUTO_CREATE_SCHEMA=1 (APP_ENV=%s): creating tables from "
            "SQLAlchemy metadata, bypassing Alembic. Dev/test only.",
            settings.app_env)
        metadata.create_all(bind=bind)
        return "auto-create"
    verify_schema_at_head(bind)
    return "alembic"


def run_alembic_upgrade(database_url: str) -> None:
    """Apply migrations up to head against ``database_url`` in-process.

    Used by the demo seed so a demo database gets the real migrated
    schema instead of metadata.create_all drift.
    """
    command.upgrade(alembic_config(database_url), "head")
