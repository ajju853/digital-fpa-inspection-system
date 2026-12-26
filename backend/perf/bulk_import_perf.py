"""Phase 6 performance measurement: bulk machine import + QR label PDF.

Isolated temp SQLite DB (same env pattern as backend/tests/conftest.py),
FastAPI TestClient, synthetic rows only. Measures preview and commit
separately at 100/500/1000/5000 machine rows, QR PDF generation for
41 machines, and concurrent duplicate import submission behaviour.
Peak RSS via resource.getrusage (ru_maxrss, KiB on Linux).

Run from backend/:  .venv/bin/python perf/bulk_import_perf.py
Prints one JSON object with all measurements.
"""
import io
import json
import os
import resource
import sys
import tempfile
import threading
import time
import uuid

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
_tmp = tempfile.mkdtemp(prefix="fpa-perf-")
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/perf.db"
os.environ["STORAGE_DIR"] = os.path.join(_tmp, "storage")
os.environ["SEED_DEMO_USERS"] = "1"
os.environ["DEMO_USER_PASSWORD"] = "ChangeMe@123"

from fastapi.testclient import TestClient  # noqa: E402
from openpyxl import Workbook  # noqa: E402

from app.main import app  # noqa: E402

HEADERS = ["machine_code", "machine_name", "production_area",
           "machine_type", "location", "description", "active_status"]
XLSX_MIME = ("application/vnd.openxmlformats-officedocument"
             ".spreadsheetml.sheet")
AREAS = ["MOULDING", "ASSEMBLY_ONLINE", "FIREWALL"]


def peak_rss_mb():
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)


def make_xlsx(n, tag):
    wb = Workbook()
    ws = wb.active
    ws.append(HEADERS)
    for i in range(n):
        ws.append([f"PERF-{tag}-{i:05d}", f"Perf Machine {tag} {i}",
                   AREAS[i % len(AREAS)], "Injection", f"Bay {i % 20}",
                   "synthetic perf row", "ACTIVE"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def login(client):
    r = client.post("/api/v1/auth/login",
                    json={"username": "admin", "password": "ChangeMe@123"})
    assert r.status_code == 200, r.text
    body = r.json()
    if body["user"]["must_change_password"]:
        new = "ChangeMe@123!9"
        ch = client.post(
            "/api/v1/auth/change-password",
            headers={"Authorization": f"Bearer {body['access_token']}"},
            json={"current_password": "ChangeMe@123", "new_password": new})
        assert ch.status_code == 200, ch.text
        r = client.post("/api/v1/auth/login",
                        json={"username": "admin", "password": new})
        assert r.status_code == 200, r.text
        body = r.json()
    return {"Authorization": f"Bearer {body['access_token']}"}


def preview(client, headers, content, filename="perf.xlsx"):
    return client.post("/api/v1/imports/machines/preview", headers=headers,
                       files={"file": (filename, io.BytesIO(content),
                                       XLSX_MIME)},
                       data={"mode": "create_only"})


def commit(client, headers, job_id):
    return client.post("/api/v1/imports/machines/commit", headers=headers,
                       json={"job_id": job_id})


def main():
    results = {"db": "isolated temp SQLite (conftest pattern)",
               "rss_mb_at_start": peak_rss_mb(), "imports": []}
    with TestClient(app) as client:
        headers = login(client)

        # --- QR PDF for 41 machines (seeded fleet, before perf imports) ---
        listing = client.get("/api/v1/qr-labels/machines",
                             headers=headers).json()
        machines = listing["data"] if isinstance(listing, dict) else listing
        ids = [m["id"] for m in machines][:41]
        results["seeded_active_machines"] = len(machines)
        t0 = time.perf_counter()
        r = client.post("/api/v1/qr-labels/pdf", headers=headers,
                        json={"machine_ids": ids})
        qr_s = time.perf_counter() - t0
        results["qr_pdf_41"] = {
            "machines_requested": len(ids), "status": r.status_code,
            "seconds": round(qr_s, 3), "pdf_bytes": len(r.content),
            "peak_rss_mb_after": peak_rss_mb()}
        assert r.status_code == 200, r.text[:500]

        # --- machine import preview+commit at each size ---
        for n in (100, 500, 1000, 5000):
            tag = uuid.uuid4().hex[:6].upper()
            t0 = time.perf_counter()
            content = make_xlsx(n, tag)
            gen_s = time.perf_counter() - t0
            rss_before = peak_rss_mb()
            t0 = time.perf_counter()
            r = preview(client, headers, content)
            preview_s = time.perf_counter() - t0
            assert r.status_code == 200, (n, r.text[:500])
            body = r.json()
            t0 = time.perf_counter()
            r2 = commit(client, headers, body["job_id"])
            commit_s = time.perf_counter() - t0
            assert r2.status_code == 200, (n, r2.text[:500])
            results["imports"].append({
                "rows": n, "xlsx_bytes": len(content),
                "xlsx_generation_seconds_excluded": round(gen_s, 3),
                "preview_seconds": round(preview_s, 3),
                "commit_seconds": round(commit_s, 3),
                "preview_plus_commit_seconds": round(preview_s + commit_s, 3),
                "counts": body["counts"],
                "summary": r2.json().get("summary"),
                "peak_rss_mb_before": rss_before,
                "peak_rss_mb_after": peak_rss_mb()})

        # --- concurrent duplicate submission ---
        # Same file previewed twice concurrently, then both jobs committed
        # concurrently: exactly one commit should win; the other must be
        # rejected (file-hash idempotency) without double-creating rows.
        dup_content = make_xlsx(50, "DUP" + uuid.uuid4().hex[:4].upper())
        barrier = threading.Barrier(2)
        outcomes = {}

        def worker(idx):
            with TestClient(app) as c:
                barrier.wait(timeout=30)
                t0 = time.perf_counter()
                rp = preview(c, headers, dup_content, "dup.xlsx")
                entry = {"preview_status": rp.status_code,
                         "preview_seconds": round(time.perf_counter() - t0, 3)}
                if rp.status_code == 200:
                    entry["job_id"] = rp.json()["job_id"]
                    barrier.wait(timeout=30)
                    t0 = time.perf_counter()
                    rc = commit(c, headers, entry["job_id"])
                    entry["commit_status"] = rc.status_code
                    entry["commit_seconds"] = round(
                        time.perf_counter() - t0, 3)
                    body = rc.json() if rc.headers.get(
                        "content-type", "").startswith(
                        "application/json") else {}
                    entry["commit_summary"] = body.get("summary")
                    entry["commit_error"] = body.get("error")
                outcomes[idx] = entry

        threads = [threading.Thread(target=worker, args=(i,))
                   for i in range(2)]
        t0 = time.perf_counter()
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=120)
        results["concurrent_duplicate"] = {
            "rows": 50, "threads": 2,
            "wall_seconds": round(time.perf_counter() - t0, 3),
            "outcomes": [outcomes.get(i) for i in range(2)]}

        # Re-preview of the already-committed exact file (sequential).
        r = preview(client, headers, dup_content, "dup.xlsx")
        results["repreview_committed_file"] = {
            "status": r.status_code,
            "body": r.json() if r.headers.get("content-type", "").startswith(
                "application/json") else r.text[:300]}
        results["peak_rss_mb_final"] = peak_rss_mb()
    print(json.dumps(results, indent=2, default=str))


if __name__ == "__main__":
    main()
