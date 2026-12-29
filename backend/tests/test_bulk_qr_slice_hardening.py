"""Slice hardening: bulk formula guard parity + QR list N+1.

Regression evidence (live probe, temp DB): machine names starting
- / | / % / DEL+"=" / BOM+"=" previewed valid and committed, while
every export guard treats = + - @ | % as formula starts; and
GET /qr-labels/machines ran 44 SQL queries for 41 machines
(_active_qr/_latest_qr_status per machine).
"""
import io
import uuid

from openpyxl import Workbook
from sqlalchemy import event

from tests.conftest import auth
from tests.test_bulk_import_qr import MACHINE_HEADERS, commit, make_xlsx, preview


def test_bulk_preview_rejects_all_formula_starts(client, tokens):
    s = uuid.uuid4().hex[:6].upper()
    names = ["-2+3+cmd", "|calc", "%calc", "\x7f=cmd", "\ufeff=cmd",
             "=cmd", "+cmd", "@SUM(1+1)"]
    rows = [[f"FH-{s}-{i}", name, "Moulding", "", "", "", "INACTIVE"]
            for i, name in enumerate(names)]
    # Literal string cells, not formula cells (openpyxl would
    # otherwise store =/+/@-leading values as formulas).
    wb = Workbook()
    ws = wb.active
    ws.append(MACHINE_HEADERS)
    for row in rows:
        ws.append(row)
    for row_idx in range(2, 2 + len(rows)):
        ws.cell(row=row_idx, column=2).data_type = "s"
    buf = io.BytesIO()
    wb.save(buf)
    job = preview(client, tokens, "machines", buf.getvalue()).json()
    assert job["counts"]["invalid"] == len(names), job["rows"]
    assert all(any("must not start with" in e for e in r["errors"])
               for r in job["rows"])
    r = commit(client, tokens, "machines", job["job_id"])
    assert r.json()["summary"]["created"] == 0
    # SQL cross-check: nothing landed in master data.
    from app import models
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        assert db.query(models.Machine).filter(
            models.Machine.code.like(f"FH-{s}-%")).count() == 0
    finally:
        db.close()


def test_qr_label_machines_query_count_bounded(client, tokens):
    from app.database import engine
    counts = {"n": 0}

    def counter(conn, cursor, statement, parameters, context, executemany):
        counts["n"] += 1

    event.listen(engine, "before_cursor_execute", counter)
    try:
        r = client.get("/api/v1/qr-labels/machines",
                       headers=auth(tokens, "qm01"))
    finally:
        event.remove(engine, "before_cursor_execute", counter)
    assert r.status_code == 200, r.text
    assert len(r.json()["data"]) >= 41
    # Auth + machines/areas + one batched QR query; was 44 for 41 rows.
    assert counts["n"] <= 8, counts
