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
