"""DB-perf slice regressions: SQLite FK enforcement + filter/sort indexes.

SQLite defaults PRAGMA foreign_keys=OFF per connection; app/database.py
must turn it on (PostgreSQL always enforces FKs, so SQLite silently
accepting orphans was a dev/prod divergence). The six indexes below
serve confirmed list/queue filter+sort shapes that previously led no
index (see alembic f0a1b2c3d4e5).
"""
import uuid

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.database import Base, SessionLocal, engine
from app import models  # noqa: F401  (register tables)
from app import bulk_import_models, containment_models  # noqa: F401
from app import fpa_trigger_models, ncr_models, sqm_models  # noqa: F401

EXPECTED_INDEXES = {
    "audit_logs": ("ix_audit_created_id", ["created_at", "id"]),
    "ncr_records": ("ix_ncr_part_created", ["part_id", "created_at"]),
    "quarantine_records": ("ix_quarantine_part_created",
                           ["part_id", "created_at"]),
    "fpa_requirements": ("ix_fpa_req_status_created",
                         ["status", "created_at"]),
    "import_jobs": ("ix_import_jobs_entity_created",
                    ["entity_type", "created_at"]),
    "iqc_inspections": ("ix_iqc_inspector_created",
                        ["inspector_id", "created_at"]),
}


def test_sqlite_foreign_keys_and_busy_timeout_pragmas():
    with engine.connect() as conn:
        assert conn.execute(text("PRAGMA foreign_keys")).scalar() == 1
        assert conn.execute(text("PRAGMA busy_timeout")).scalar() == 30000


def test_sqlite_orphan_insert_rejected():
    db = SessionLocal()
    try:
        with pytest.raises(IntegrityError):
            db.execute(text(
                "INSERT INTO notifications "
                "(id, user_id, type, title, body, is_read, push_status, "
                "push_attempts, created_at, updated_at) VALUES "
                "(:id, :user_id, 'TEST', 't', 'b', 0, 'PENDING', 0, "
                "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"),
                {"id": uuid.uuid4().hex, "user_id": uuid.uuid4().hex})
            db.commit()
    finally:
        db.rollback()
        db.close()


def test_filter_sort_indexes_in_metadata_and_db():
    inspector = inspect(engine)
    for table, (name, columns) in EXPECTED_INDEXES.items():
        meta = {idx.name: [c.name for c in idx.columns]
                for idx in Base.metadata.tables[table].indexes}
        assert meta.get(name) == columns, (table, meta)
        live = {idx["name"]: idx["column_names"]
                for idx in inspector.get_indexes(table)}
        assert live.get(name) == columns, (table, live)
