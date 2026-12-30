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


def test_symlinked_sandbox_db_refused(tmp_path, monkeypatch):
    real = tmp_path / "fpa.db"
    real.write_bytes(b"real")
    link = tmp_path / "fpa_uat_sandbox.db"
    try:
        link.symlink_to(real)
    except OSError:
        import pytest
        pytest.skip("symlinks not permitted on this platform")
    monkeypatch.setattr(seed_uat, "SANDBOX_DIR", tmp_path)
    monkeypatch.setattr(seed_uat, "SANDBOX_DB", link)
    monkeypatch.setattr(seed_uat, "SANDBOX_STORAGE", tmp_path / "storage")
    monkeypatch.setattr(seed_uat, "REAL_DB", real)
    assert seed_uat.sandbox_path_violations()


def test_existing_sandbox_db_upgraded_to_head(tmp_path, monkeypatch):
    """Existing (behind-head/empty) sandbox DB is upgraded in place,
    not left for the app to refuse booting on."""
    import sqlite3
    sandbox_dir = tmp_path / "uat_sandbox"
    sandbox_dir.mkdir()
    db_path = sandbox_dir / "fpa_uat_sandbox.db"
    db_path.write_bytes(b"")  # existing but unmigrated
    monkeypatch.setattr(seed_uat, "SANDBOX_DIR", sandbox_dir)
    monkeypatch.setattr(seed_uat, "SANDBOX_DB", db_path)
    monkeypatch.setattr(seed_uat, "SANDBOX_STORAGE", sandbox_dir / "storage")
    how = seed_uat.prepare_sandbox(reset=False)
    assert "upgraded to Alembic head" in how
    conn = sqlite3.connect(str(db_path))
    try:
        stamped = conn.execute(
            "SELECT version_num FROM alembic_version").fetchall()
        assert len(stamped) == 1
        assert conn.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        conn.close()
