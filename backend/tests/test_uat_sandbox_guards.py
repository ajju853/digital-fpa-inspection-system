"""UAT sandbox seeder safety guards: refuse production / real DB / real
storage, and never point the sandbox at backend/fpa.db."""
import importlib.util
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "seed_uat_sandbox", REPO / "scripts" / "seed_uat_sandbox.py")
seed_uat = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(seed_uat)


def test_refuses_production():
    assert seed_uat.guard_violations({"APP_ENV": "production"})
    assert seed_uat.guard_violations({"ENVIRONMENT": "prod"})
    assert not seed_uat.guard_violations({"APP_ENV": "development"})
    assert not seed_uat.guard_violations({"APP_ENV": "uat"})


def test_refuses_real_db_and_storage():
    real_db = seed_uat.REAL_DB
    assert seed_uat.guard_violations(
        {"DATABASE_URL": f"sqlite:///{real_db}"})
    assert seed_uat.guard_violations(
        {"DATABASE_URL": "sqlite:///./fpa.db"})
    assert seed_uat.guard_violations(
        {"STORAGE_DIR": str(seed_uat.REAL_STORAGE)})
    assert seed_uat.guard_violations({"STORAGE_DIR": "./storage"})


def test_sandbox_paths_are_isolated():
    assert seed_uat.SANDBOX_DB != seed_uat.REAL_DB
    assert seed_uat.SANDBOX_STORAGE != seed_uat.REAL_STORAGE
    assert "uat_sandbox" in str(seed_uat.SANDBOX_DB)
    assert not seed_uat.guard_violations({
        "APP_ENV": "development",
        "DATABASE_URL": f"sqlite:///{seed_uat.SANDBOX_DB}",
        "STORAGE_DIR": str(seed_uat.SANDBOX_STORAGE)})
