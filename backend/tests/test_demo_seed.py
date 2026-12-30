"""DEMO seed framework tests: safety guard, deterministic generation,
integrity validation, dashboard cross-check (small N for CI speed)."""
import os
import tempfile

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from seed.demo import assert_safe_database, generate
from seed.validation import validate


def test_safety_guard_refuses_production():
    with pytest.raises(SystemExit):
        assert_safe_database("postgresql://user:pass@prod-db.example.com/fpa")
    with pytest.raises(SystemExit):
        assert_safe_database("postgresql://user:pass@db.internal/fpa")
    assert_safe_database("sqlite:///./demo.db")  # local ok
    assert_safe_database("postgresql://user:pass@localhost:5432/fpa_demo")


def test_generate_and_validate_small_dataset():
    tmp = tempfile.mkdtemp()
    engine = create_engine(f"sqlite:///{tmp}/demo.db")
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine)()
    summary = generate(db, target_inspections=300, storage_dir=f"{tmp}/storage")
    assert summary["created"] == 300
    assert summary["users"] == {"INSPECTOR": 20, "QUALITY_ENGINEER": 6,
                                "QUALITY_MANAGER": 3, "ADMINISTRATOR": 2}
    assert summary["parts"] == 100
    assert summary["machines"] == 41
    report = validate(db)
    assert report["passed"], report["checks"]
    assert report["total_inspections"] == 300
    # Idempotent top-up: re-run creates nothing new
    again = generate(db, target_inspections=300, storage_dir=f"{tmp}/storage")
    assert again["created"] == 0
    db.close()


def test_generate_verdicts_set_under_autoflush_false_session():
    """Regression (part-4 E2E): generate() via the app SessionLocal
    (autoflush=False) left submitted demo checkpoints verdict=UNSET —
    insp.checkpoint_results lazy-load missed unflushed rows — so
    dashboard OK/NG and NG pareto counted ~none of the demo data."""
    from app import models
    tmp = tempfile.mkdtemp()
    engine = create_engine(f"sqlite:///{tmp}/demo.db")
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine, autoflush=False,
                      expire_on_commit=False)()
    summary = generate(db, target_inspections=60,
                       storage_dir=f"{tmp}/storage")
    assert summary["created"] == 60
    rows = (db.query(models.InspectionCheckpoint)
            .join(models.Inspection,
                  models.Inspection.id
                  == models.InspectionCheckpoint.inspection_id)
            .filter(models.Inspection.submitted_at.isnot(None),
                    models.InspectionCheckpoint.result_value.isnot(None))
            .all())
    assert rows
    assert all(r.verdict in ("PASS", "NG") for r in rows), \
        [(r.result_value, r.verdict) for r in rows if r.verdict == "UNSET"][:5]
    assert any(r.verdict == "NG" for r in rows)
    # Repair pass: corrupt verdicts back to UNSET, re-run heals them
    # without creating new inspections.
    for r in rows:
        r.verdict = "UNSET"
    db.commit()
    again = generate(db, target_inspections=60,
                     storage_dir=f"{tmp}/storage")
    assert again["created"] == 0
    assert again["verdicts_repaired"] == len(rows)
    db.expire_all()
    assert all(r.verdict in ("PASS", "NG") for r in rows)
    db.close()


def test_safety_guard_refuses_real_fpa_db_and_fake_localhost():
    # The real backend/fpa.db is a local sqlite file; every spelling
    # of it must be refused, not just production-looking URLs.
    for url in ("sqlite:///./fpa.db", "sqlite:///fpa.db",
                "sqlite:///../backend/fpa.db"):
        with pytest.raises(SystemExit):
            assert_safe_database(url)
    # Substring "localhost" in a remote hostname is not local.
    with pytest.raises(SystemExit):
        assert_safe_database(
            "postgresql://user:pass@localhost.attacker.example/fpa")
    assert_safe_database("sqlite:///./demo.db")
    assert_safe_database("postgresql://user:pass@127.0.0.1:5432/fpa_demo")
