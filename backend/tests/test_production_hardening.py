"""Production-hardening regression tests (Ajju items 3 and 7).

Item 3: production startup must refuse a missing/default/short JWT_SECRET.
Item 7: schema is Alembic-only; AUTO_CREATE_SCHEMA is a dev/test-only flag
and startup verifies the DB is at the Alembic head otherwise.
"""
import logging
import os
import subprocess
import sys

import pytest
from sqlalchemy import create_engine, inspect, text

from app.config import DEV_JWT_SECRET, Settings, validate_production_settings
from app.database import Base
from app.schema_guard import (current_revisions, ensure_schema,
                              run_alembic_upgrade, script_heads,
                              verify_schema_at_head)

BACKEND_DIR = os.path.join(os.path.dirname(__file__), "..")
STRONG_SECRET = "k7Q9x2Lm8Vp4Zr6Ts1Wd3Yb5Nc0Hf7Jg9Aq2Sx4Ev6Ru8"  # 46 chars


# ---------------- Item 3: JWT secret validation ----------------

def test_prod_missing_jwt_secret_fails():
    settings = Settings({"APP_ENV": "production"})
    with pytest.raises(RuntimeError, match="JWT_SECRET is not set"):
        validate_production_settings(settings)


def test_prod_empty_jwt_secret_fails():
    settings = Settings({"APP_ENV": "production", "JWT_SECRET": "  "})
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        validate_production_settings(settings)


def test_prod_dev_default_jwt_secret_fails():
    settings = Settings({"APP_ENV": "production",
                         "JWT_SECRET": DEV_JWT_SECRET})
    with pytest.raises(RuntimeError, match="development default"):
        validate_production_settings(settings)


def test_prod_placeholder_jwt_secret_fails_even_if_long():
    settings = Settings({"APP_ENV": "prod",
                         "JWT_SECRET": "change-me-please-change-me-1234567890"})
    with pytest.raises(RuntimeError, match="placeholder"):
        validate_production_settings(settings)


def test_prod_short_jwt_secret_fails():
    settings = Settings({"APP_ENV": "production", "JWT_SECRET": "x" * 31})
    with pytest.raises(RuntimeError, match="shorter than 32"):
        validate_production_settings(settings)


# SEC-FPA-032: production also requires explicit CORS_ORIGINS.
PROD_CORS = {"CORS_ORIGINS": "https://fpa.example.com"}


def test_prod_strong_jwt_secret_ok():
    settings = Settings({"APP_ENV": "production",
                         "JWT_SECRET": STRONG_SECRET, **PROD_CORS})
    assert settings.is_production
    assert validate_production_settings(settings) is settings


def test_environment_alias_and_prod_spelling():
    missing = Settings({"ENVIRONMENT": "Production"})
    assert missing.is_production
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        validate_production_settings(missing)
    ok = Settings({"ENVIRONMENT": "prod", "JWT_SECRET": STRONG_SECRET,
                   **PROD_CORS})
    assert ok.is_production
    validate_production_settings(ok)


def test_app_env_takes_precedence_over_environment():
    settings = Settings({"APP_ENV": "development",
                         "ENVIRONMENT": "production"})
    assert not settings.is_production
    validate_production_settings(settings)  # warns only, no raise


@pytest.mark.parametrize("env", ["development", "test", "staging", ""])
def test_non_prod_default_secret_warns_not_raises(env, caplog):
    settings = Settings({"APP_ENV": env} if env else {})
    assert not settings.is_production
    with caplog.at_level(logging.WARNING, logger="app.config"):
        validate_production_settings(settings)
    assert "JWT" in caplog.text


def test_non_prod_short_secret_warns_not_raises(caplog):
    settings = Settings({"APP_ENV": "development", "JWT_SECRET": "short"})
    with caplog.at_level(logging.WARNING, logger="app.config"):
        validate_production_settings(settings)
    assert "shorter than 32" in caplog.text


def test_prod_auto_create_schema_fails_validation():
    settings = Settings({"APP_ENV": "production",
                         "JWT_SECRET": STRONG_SECRET,
                         "AUTO_CREATE_SCHEMA": "1"})
    with pytest.raises(RuntimeError, match="AUTO_CREATE_SCHEMA"):
        validate_production_settings(settings)


# ---------------- FPA-QA-002: demo users refused in production ----------------

@pytest.mark.parametrize("value", ["1", "true", "yes", "on"])
def test_prod_seed_demo_users_fails_validation(value):
    settings = Settings({"APP_ENV": "production",
                         "JWT_SECRET": STRONG_SECRET,
                         "SEED_DEMO_USERS": value})
    with pytest.raises(RuntimeError, match="SEED_DEMO_USERS"):
        validate_production_settings(settings)


def test_nonprod_seed_demo_users_ok():
    settings = Settings({"APP_ENV": "development",
                         "JWT_SECRET": STRONG_SECRET,
                         "SEED_DEMO_USERS": "1"})
    assert validate_production_settings(settings) is settings


def test_seed_refuses_demo_users_in_production(monkeypatch):
    """Defence in depth: seed() itself refuses, env flag or explicit arg,
    before touching the DB (db=None proves no DB access happens first)."""
    from app.seed import seed
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SEED_DEMO_USERS", "1")
    with pytest.raises(RuntimeError, match="demo users in production"):
        seed(None)
    monkeypatch.delenv("SEED_DEMO_USERS")
    with pytest.raises(RuntimeError, match="demo users in production"):
        seed(None, demo_users=True)


def _run_app_startup_subprocess(tmp_path, extra_env):
    env = dict(os.environ)
    for key in ("JWT_SECRET", "ENVIRONMENT", "SEED_DEMO_USERS",
                "AUTO_CREATE_SCHEMA"):
        env.pop(key, None)
    env.update({
        "PYTHONPATH": BACKEND_DIR,
        "DATABASE_URL": f"sqlite:///{tmp_path}/startup.db",
        "STORAGE_DIR": str(tmp_path / "storage"),
        "APP_ENV": "production",
    })
    env.update(extra_env)
    code = ("from fastapi.testclient import TestClient\n"
            "from app.main import app\n"
            "with TestClient(app):\n"
            "    pass\n")
    return subprocess.run(
        [sys.executable, "-c", code], cwd=BACKEND_DIR, env=env,
        capture_output=True, text=True, timeout=120)


def test_app_startup_refuses_prod_without_jwt_secret(tmp_path):
    """Wiring proof: real app startup (not just the validator) fails."""
    result = _run_app_startup_subprocess(tmp_path, {})
    assert result.returncode != 0
    assert "JWT_SECRET is not set" in (result.stdout + result.stderr)


def test_app_startup_refuses_prod_with_seed_demo_users(tmp_path):
    """FPA-QA-002 wiring proof: even with a strong JWT secret, real app
    startup refuses SEED_DEMO_USERS=1 in production (no demo admin)."""
    result = _run_app_startup_subprocess(tmp_path, {
        "JWT_SECRET": STRONG_SECRET, "SEED_DEMO_USERS": "1"})
    assert result.returncode != 0
    assert "SEED_DEMO_USERS" in (result.stdout + result.stderr)


# ---------------- Item 7: Alembic-only schema ----------------

def test_single_alembic_head():
    """Two heads make `alembic upgrade head` fail at deploy time."""
    assert len(script_heads()) == 1


def test_schema_check_passes_at_head_on_migrated_db(tmp_path):
    url = f"sqlite:///{tmp_path}/migrated.db"
    run_alembic_upgrade(url)
    engine = create_engine(url)
    assert current_revisions(engine) == script_heads()
    assert verify_schema_at_head(engine) == script_heads()
    assert "users" in inspect(engine).get_table_names()


def test_schema_check_fails_when_alembic_version_missing(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/empty.db")
    assert current_revisions(engine) is None
    with pytest.raises(RuntimeError, match="alembic upgrade head"):
        verify_schema_at_head(engine)


def test_schema_check_fails_when_behind_head(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/behind.db")
    with engine.begin() as conn:
        conn.execute(text(
            "CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"))
        # Initial-schema revision: a real ancestor, far behind head.
        conn.execute(text(
            "INSERT INTO alembic_version VALUES ('d9041cd664c3')"))
    with pytest.raises(RuntimeError, match="not at the Alembic head"):
        verify_schema_at_head(engine)


def test_prod_auto_create_schema_refused_and_creates_nothing(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/prod.db")
    settings = Settings({"APP_ENV": "production",
                         "JWT_SECRET": STRONG_SECRET,
                         "AUTO_CREATE_SCHEMA": "1"})
    with pytest.raises(RuntimeError, match="AUTO_CREATE_SCHEMA"):
        ensure_schema(engine, settings, Base.metadata)
    assert inspect(engine).get_table_names() == []


def test_dev_auto_create_schema_flag_creates_schema(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/dev.db")
    settings = Settings({"APP_ENV": "development",
                         "AUTO_CREATE_SCHEMA": "1"})
    assert ensure_schema(engine, settings, Base.metadata) == "auto-create"
    tables = inspect(engine).get_table_names()
    assert "users" in tables and "inspections" in tables


def test_dev_without_flag_still_requires_alembic(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/dev-noflag.db")
    settings = Settings({"APP_ENV": "development"})
    with pytest.raises(RuntimeError, match="alembic upgrade head"):
        ensure_schema(engine, settings, Base.metadata)
    assert inspect(engine).get_table_names() == []


def test_app_startup_refuses_prod_on_unmigrated_db(tmp_path):
    """Wiring proof: strong secret + production + empty DB -> schema gate."""
    result = _run_app_startup_subprocess(
        tmp_path, {"JWT_SECRET": STRONG_SECRET, **PROD_CORS})
    assert result.returncode != 0
    assert "alembic upgrade head" in (result.stdout + result.stderr)


def test_demo_seed_refused_in_production_env(monkeypatch, tmp_path):
    from seed.demo import main as demo_main
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/demo.db")
    monkeypatch.setattr(sys, "argv",
                        ["seed.demo", "--confirm-demo", "--allow-create-all",
                         "--inspections", "0"])
    with pytest.raises(SystemExit, match="production"):
        demo_main()
    assert not (tmp_path / "demo.db").exists()
