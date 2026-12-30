#!/usr/bin/env python3
"""Isolated UAT Sandbox seeder for Digital FPA (Web / TV / Mobile).

Creates rich, clearly-labelled UAT/DEMO data for every QMS + SQM screen
through the real FastAPI routes (TestClient, distinct role logins, RBAC /
four-eyes / audit chain all enforced -- no raw-SQL bypass).

Safety (non-negotiable):
  * Sandbox runtime lives in ``backend/uat_sandbox/`` (git-ignored):
    ``fpa_uat_sandbox.db`` + ``storage/``. ``backend/fpa.db`` and
    ``backend/storage/`` are NEVER written; fpa.db is fingerprinted
    (size/mtime/sha256) before and after and asserted unchanged.
  * Refuses to run (exit 2) when APP_ENV/ENVIRONMENT is production/prod,
    when DATABASE_URL points at backend/fpa.db, or when STORAGE_DIR
    points at backend/storage.
  * On --reset the sandbox DB is recreated: a read-only SQLite backup
    snapshot of backend/fpa.db when that DB is Alembic-stamped (so the
    existing machines/parts/users/history carry over), then
    ``alembic upgrade head``; otherwise a fresh migrated DB + demo seed.
  * Password for UAT role users comes from $UAT_PASSWORD (default below,
    sandbox-only). Tokens are never printed.

Run (repo root):
    backend/.venv/bin/python scripts/seed_uat_sandbox.py --reset
    python scripts/seed_uat_sandbox.py            # verify-only if seeded
Then start it with scripts/start_uat_sandbox.ps1 (Windows) or:
    APP_ENV=development DATABASE_URL=sqlite:///<abs>/backend/uat_sandbox/fpa_uat_sandbox.db \\
    STORAGE_DIR=<abs>/backend/uat_sandbox/storage \\
    backend/.venv/bin/uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port 8000
"""
import argparse
import hashlib
import io
import os
import shutil
import sqlite3
import sys
import uuid
from datetime import date, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
BACKEND = REPO / "backend"
SANDBOX_DIR = BACKEND / "uat_sandbox"
SANDBOX_DB = SANDBOX_DIR / "fpa_uat_sandbox.db"
SANDBOX_STORAGE = SANDBOX_DIR / "storage"
REAL_DB = BACKEND / "fpa.db"
REAL_STORAGE = BACKEND / "storage"
DEFAULT_UAT_PASSWORD = "UatSandbox@123"
INITIAL_DEMO_PASSWORD = "UatInitial@123"  # must differ from UAT password
PRODUCTION_ENVS = {"production", "prod"}


# ---------------------------------------------------------------- guards
def _sqlite_path(url):
    """Filesystem path of a sqlite DATABASE_URL, or None if not a file DB."""
    if not url or not url.startswith("sqlite:"):
        return None
    rest = url[len("sqlite:"):]
    if rest.startswith("///"):
        rest = rest[3:]
    elif rest.startswith("//"):
        rest = rest[2:]
    rest = rest.split("?", 1)[0]
    if not rest or rest == ":memory:":
        return None
    p = Path(rest)
    if p.is_absolute():
        return p.resolve()
    # Relative sqlite paths are CWD-relative for SQLAlchemy; also check
    # the backend-relative reading so either spelling of the real DB
    # is refused.
    for base in (Path.cwd(), BACKEND):
        if (base / p).resolve() == REAL_DB.resolve():
            return REAL_DB.resolve()
    return (Path.cwd() / p).resolve()


def guard_violations(environ):
    """Pure safety check (unit-tested): reasons this run must refuse."""
    problems = []
    env_name = (environ.get("APP_ENV") or environ.get("ENVIRONMENT")
                or "").strip().lower()
    if env_name in PRODUCTION_ENVS:
        problems.append(f"APP_ENV/ENVIRONMENT={env_name} is production; "
                        "the UAT sandbox seeder never runs in production")
    db_path = _sqlite_path(environ.get("DATABASE_URL", ""))
    if db_path is not None and db_path == REAL_DB.resolve():
        problems.append("DATABASE_URL points at backend/fpa.db; "
                        "refusing to touch the real database")
    storage = environ.get("STORAGE_DIR", "")
    if storage:
        sp = Path(storage)
        candidates = [sp.resolve()] if sp.is_absolute() else [
            (Path.cwd() / sp).resolve(), (BACKEND / sp).resolve()]
        if REAL_STORAGE.resolve() in candidates:
            problems.append("STORAGE_DIR points at backend/storage; "
                            "refusing to touch real uploaded files")
    return problems


def fingerprint(path):
    if not path.exists():
        return None
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    st = path.stat()
    return (st.st_size, st.st_mtime_ns, h.hexdigest())


def sandbox_path_violations():
    """Refuse symlinked sandbox paths escaping backend/uat_sandbox/.

    A pre-planted symlink (sandbox DB -> backend/fpa.db, storage ->
    backend/storage) would otherwise make the seeder write into the
    real database/files while claiming isolation; the fingerprint
    assert in main() would only notice after the damage.
    """
    problems = []
    for path, real in ((SANDBOX_DIR, None), (SANDBOX_DB, REAL_DB),
                       (SANDBOX_STORAGE, REAL_STORAGE)):
        if path.is_symlink():
            problems.append(
                f"{path} is a symlink to {path.resolve()}; refusing "
                "to seed through a symlinked sandbox path")
        elif real is not None and path.exists() \
                and path.resolve() == real.resolve():
            problems.append(
                f"{path} resolves to the real {real}; refusing")
    return problems


def prepare_sandbox(reset):
    """(Re)create the sandbox DB file; returns how it was built."""
    problems = sandbox_path_violations()
    if problems:
        raise SystemExit("REFUSING TO RUN: " + "; ".join(problems))
    SANDBOX_DIR.mkdir(parents=True, exist_ok=True)
    SANDBOX_STORAGE.mkdir(parents=True, exist_ok=True)
    if SANDBOX_DB.exists() and not reset:
        # An existing sandbox DB may be behind the Alembic head after
        # a pull that added migrations; upgrade it in place instead
        # of letting the app refuse to boot on a behind-head schema.
        sys.path.insert(0, str(BACKEND))
        from app.schema_guard import run_alembic_upgrade
        run_alembic_upgrade(f"sqlite:///{SANDBOX_DB}")
        return "existing sandbox DB (upgraded to Alembic head)"
    if reset:
        for suffix in ("", "-wal", "-shm", "-journal"):
            Path(str(SANDBOX_DB) + suffix).unlink(missing_ok=True)
        if SANDBOX_STORAGE.exists():
            shutil.rmtree(SANDBOX_STORAGE)
            SANDBOX_STORAGE.mkdir(parents=True)
    how = "fresh migrated DB + demo seed"
    if REAL_DB.exists():
        # Snapshot only when the real DB is Alembic-stamped, so the copy
        # can be upgraded cleanly. An unstamped legacy DB cannot be
        # upgraded safely; fall back to fresh (real DB stays untouched).
        src = sqlite3.connect(f"file:{REAL_DB}?mode=ro", uri=True)
        try:
            stamped = src.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name='alembic_version'").fetchone()
            if stamped:
                dst = sqlite3.connect(str(SANDBOX_DB))
                try:
                    src.backup(dst)
                finally:
                    dst.close()
                how = ("read-only snapshot of backend/fpa.db "
                       "+ alembic upgrade head")
        finally:
            src.close()
    # Migrate the sandbox DB to head (creates schema on a fresh file).
    sys.path.insert(0, str(BACKEND))
    from app.schema_guard import run_alembic_upgrade
    run_alembic_upgrade(f"sqlite:///{SANDBOX_DB}")
    return how


# ---------------------------------------------------------------- helpers
class Seeder:
    def __init__(self, client, password):
        self.c = client
        self.password = password
        self.h = {}          # username -> auth headers
        self.users = {}      # username -> user dict
        self.counts = {}
        self.notes = []

    def count(self, key, n=1):
        self.counts[key] = self.counts.get(key, 0) + n

    def call(self, method, path, user=None, expect=(200, 201), **kw):
        headers = dict(kw.pop("headers", {}))
        if user:
            headers.update(self.h[user])
        r = self.c.request(method, path, headers=headers, **kw)
        if r.status_code not in expect:
            raise AssertionError(
                f"{method} {path} as {user}: HTTP {r.status_code} "
                f"(want {expect}) {r.text[:400]}")
        return r

    def login(self, username, create_role=None):
        """Login, handling must_change_password; create user if missing."""
        for pw in dict.fromkeys([self.password, INITIAL_DEMO_PASSWORD, "ChangeMe@123"]):
            r = self.c.post("/api/v1/auth/login",
                            json={"username": username, "password": pw})
            if r.status_code == 200:
                body = r.json()
                if body["user"]["must_change_password"]:
                    h = {"Authorization": f"Bearer {body['access_token']}"}
                    self.call("POST", "/api/v1/auth/change-password",
                              headers=h, expect=(200,),
                              json={"current_password": pw,
                                    "new_password": self.password})
                    r = self.c.post("/api/v1/auth/login", json={
                        "username": username, "password": self.password})
                    assert r.status_code == 200, r.text[:300]
                    body = r.json()
                self.h[username] = {
                    "Authorization": f"Bearer {body['access_token']}"}
                self.users[username] = body["user"]
                return body["user"]
        if create_role and "admin" in self.h:
            self.call("POST", "/api/v1/users", "admin", expect=(201,), json={
                "username": username,
                "full_name": f"UAT {username} (sandbox)",
                "password": INITIAL_DEMO_PASSWORD,
                "email": f"{username}@uat.example.invalid",
                "roles": [create_role]})
            self.count("users_created")
            return self.login(username)
        raise AssertionError(
            f"cannot login as {username}: set UAT_PASSWORD to that "
            "account's password (snapshot DB) or re-run with --reset")

    def jpeg(self, label, color):
        from PIL import Image, ImageDraw
        img = Image.new("RGB", (640, 480), color)
        d = ImageDraw.Draw(img)
        d.rectangle([20, 20, 620, 460], outline=(255, 255, 255), width=4)
        d.text((40, 220), label, fill=(255, 255, 255))
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=85)
        return buf.getvalue()

    def pdf(self, title, lines):
        from reportlab.pdfgen import canvas
        buf = io.BytesIO()
        c = canvas.Canvas(buf)
        c.setFont("Helvetica-Bold", 14)
        c.drawString(72, 760, title)
        c.setFont("Helvetica", 11)
        y = 730
        for line in lines:
            c.drawString(72, y, line)
            y -= 20
        c.save()
        return buf.getvalue()

    def upload_photo(self, user, insp_id, photo_type, label, color,
                     checkpoint_id=None):
        payload = {"photo_type": photo_type, "content_type": "image/jpeg"}
        if checkpoint_id:
            payload["checkpoint_id"] = checkpoint_id
        photo = self.call("POST", f"/api/v1/inspections/{insp_id}/photos",
                          user, expect=(201,), json=payload).json()
        up = self.call("POST", f"/api/v1/photos/{photo['id']}/upload", user,
                       expect=(200,),
                       files={"file": ("uat.jpg", io.BytesIO(
                           self.jpeg(label, color)), "image/jpeg")}).json()
        assert up["upload_status"] == "READY", up
        self.count("photos_uploaded")

    def fill_inspection(self, user, insp, grade="A", ng=False, submit=True):
        """20 checkpoints + grade + 3 barcodes + photos (+ submit)."""
        version = insp["version"]
        results, ng_cp = [], None
        for i, cp in enumerate(insp["checkpoints"]):
            if ng and i == 4:
                ng_cp = cp["checkpoint_id"]
                results.append({"checkpoint_id": cp["checkpoint_id"],
                                "result_value": "NG",
                                "remark": "UAT demo NG: flash on rib"})
            else:
                results.append({"checkpoint_id": cp["checkpoint_id"],
                                "result_value": "OK"})
        r = self.call("PUT", f"/api/v1/inspections/{insp['id']}/checkpoints",
                      user, json={"results": results,
                                  "expected_version": version}).json()
        version = r["version"]
        grades = self.call("GET", "/api/v1/surface-grades", user).json()
        grade_id = next(g["id"] for g in grades if g["code"] == grade)
        r = self.call("PATCH", f"/api/v1/inspections/{insp['id']}", user,
                      json={"surface_grade_id": grade_id,
                            "expected_version": version}).json()
        version = r["version"]
        tag = uuid.uuid4().hex[:8].upper()
        r = self.call("PUT", f"/api/v1/inspections/{insp['id']}/barcodes",
                      user, json={"barcodes": [
                          {"barcode_type": t, "value": f"UAT-{t[:3]}-{tag}"}
                          for t in ("INTERNAL", "EXTERNAL", "BIN_CARD")],
                          "expected_version": version}).json()
        version = r["version"]
        for i, t in enumerate(("INTERNAL", "EXTERNAL", "BIN_CARD")):
            self.upload_photo(user, insp["id"], f"BARCODE_{t}",
                              f"UAT barcode {t}", (30 + i * 60, 60, 90))
        if ng_cp:
            self.upload_photo(user, insp["id"], "CHECKPOINT",
                              "UAT NG defect", (160, 40, 40),
                              checkpoint_id=ng_cp)
        if not submit:
            return insp, None
        sub = self.call("POST", f"/api/v1/inspections/{insp['id']}/submit",
                        user, headers={"Idempotency-Key": f"uat-{tag}"},
                        json={"expected_version": version}).json()
        return insp, sub

    def make_fpa(self, machine_id, rev_id, batch_lot, grade="A", ng=False,
                 material_batch_id=None, submit=True):
        payload = {"machine_id": machine_id, "part_revision_id": rev_id,
                   "batch_lot": batch_lot}
        if material_batch_id:
            payload["material_batch_id"] = material_batch_id
        insp = self.call("POST", "/api/v1/inspections", "inspector01",
                         expect=(201,), json=payload).json()
        assert len(insp["checkpoints"]) == 20, len(insp["checkpoints"])
        return self.fill_inspection("inspector01", insp, grade, ng, submit)


    # ------------------------------------------------------------ SQM
    def supplier(self, name, part_id):
        s = self.call("POST", "/api/v1/sqm/suppliers", "qe01",
                      expect=(201,), json={
                          "legal_name": name,
                          "contact_person": "UAT Contact (demo)",
                          "email": "uat-supplier@example.invalid",
                          "gst_or_tax_id": "27UATDEMO0000Z5"}).json()
        s = self.call("POST", f"/api/v1/sqm/suppliers/{s['id']}/status",
                      "qm01", json={"approval_status": "APPROVED",
                                    "remarks": "UAT sandbox QM approval",
                                    "version": s["version"]}).json()
        self.call("POST", f"/api/v1/sqm/suppliers/{s['id']}/materials",
                  "qm01", expect=(201,), json={
                      "part_id": part_id, "material_category": "RAW_MATERIAL",
                      "inspection_mode": "NORMAL", "is_primary": True,
                      "approval_status": "APPROVED"})
        self.count("suppliers")
        return s

    def lot(self, supplier, part_id, idx, verdict=None, coa=False):
        """GRN (+COA) -> IQC decide accept/reject; verdict None = pending."""
        grn = self.call("POST", "/api/v1/sqm/grn", "store01",
                        expect=(201,), json={
                            "client_event_id": f"uat-grn-{uuid.uuid4()}",
                            "supplier_id": supplier["id"],
                            "invoice_no": f"UAT-INV-{idx}",
                            "po_no": f"UAT-PO-{idx}",
                            "remarks": "UAT sandbox demo lot",
                            "lines": [{
                                "part_id": part_id,
                                "material_category": "RAW_MATERIAL",
                                "supplier_batch_no": f"UAT-SUP-{idx}",
                                "qty_received": 100, "unit": "KG",
                                "storage_bin": "UAT-BIN-A1"}]}).json()
        batch = grn["batches"][0]
        self.count("grn_lots")
        if coa:
            r = self.call("POST", f"/api/v1/sqm/grn/{grn['id']}/coa",
                          "store01", files={"file": (
                              "uat-coa.pdf", io.BytesIO(self.pdf(
                                  "UAT Certificate of Analysis (DEMO)", [
                                      f"Supplier: {supplier['legal_name']}",
                                      f"Lot: {batch['internal_lot_code']}",
                                      "Result: within UAT demo specification",
                                      "Synthetic sandbox document - not a "
                                      "real supplier certificate."])),
                              "application/pdf")}).json()
            assert r["coa"]["sha256"], r
            self.count("coa_pdfs")
        if verdict is None:
            self.count("iqc_pending_lots")
            return batch, None
        iqc = self.call("POST", "/api/v1/sqm/iqc", "inspector01",
                        expect=(201,), json={"batch_id": batch["id"],
                                             "sample_qty": 10}).json()
        if verdict == "ACCEPTED":
            results = [
                {"check_label": "UAT Packaging intact",
                 "is_mandatory": True, "verdict": "OK"},
                {"check_label": "UAT Width", "is_mandatory": True,
                 "spec_min": 9.5, "spec_max": 10.5, "unit": "mm",
                 "measured_value": 10.1, "verdict": "OK"}]
            rejected = 0
        else:
            results = [{"check_label": "UAT Colour match",
                        "is_mandatory": True, "verdict": "NG",
                        "remark": "UAT demo shade off"}]
            rejected = 2
        self.call("PUT", f"/api/v1/sqm/iqc/{iqc['id']}/results",
                  "inspector01", json={"results": results, "sample_qty": 10,
                                       "inspected_qty": 10,
                                       "rejected_qty": rejected})
        done = self.call("POST", f"/api/v1/sqm/iqc/{iqc['id']}/submit",
                         "inspector01", json={}).json()
        assert done["verdict"] == verdict, done
        self.count(f"iqc_{verdict.lower()}")
        if verdict == "ACCEPTED":
            rel = self.call("POST",
                            f"/api/v1/sqm/batches/{batch['id']}/release",
                            "qe01", json={}).json()
            assert rel["iqc_status"] == "RELEASED", rel
            batch = rel
        return batch, done

    def seed_sqm(self, part_id):
        a = self.supplier("UAT Supplier A - Rated High (DEMO)", part_id)
        b = self.supplier("UAT Supplier B - Mixed Tier C (DEMO)", part_id)
        c = self.supplier("UAT Supplier C - Unrated No Data (DEMO)", part_id)
        accepted_batch = None
        for i in range(5):                      # A: 5A/0R -> Tier A
            batch, _ = self.lot(a, part_id, f"A{i+1}", "ACCEPTED")
            accepted_batch = accepted_batch or batch
        rejected_iqc = None
        for i in range(5):                      # B: 4A/1R -> Tier C, COAs
            verdict = "REJECTED" if i == 4 else "ACCEPTED"
            _, done = self.lot(b, part_id, f"B{i+1}", verdict, coa=True)
            if verdict == "REJECTED":
                rejected_iqc = done
        for i in range(2):                      # C: 2 lots -> UNRATED
            self.lot(c, part_id, f"C{i+1}", "ACCEPTED")
        self.lot(a, part_id, "PENDING1", None)  # click-test deciding live
        scar = self.call("POST", "/api/v1/sqm/scars", "qe01",
                         expect=(201,), json={
                             "iqc_id": rejected_iqc["id"],
                             "client_event_id": f"uat-scar-{uuid.uuid4()}",
                             "defect_category": "UAT Colour match",
                             "problem_statement":
                                 "UAT demo SCAR from IQC reject"}).json()
        self.count("scars_open")
        r = self.call("GET", f"/api/v1/sqm/scars/{scar['id']}/pdf", "qe01")
        assert r.content.startswith(b"%PDF-"), r.content[:20]
        self.count("scar_pdf_verified")
        tiers = {}
        for label, sup in (("A", a), ("B", b), ("C", c)):
            card = self.call(
                "GET", f"/api/v1/sqm/suppliers/{sup['id']}/scorecard",
                "qe01").json()
            tiers[label] = (card["tier"], card["composite_score"],
                            card["decided_lots"])
        assert tiers["A"][0] == "A", tiers
        assert tiers["B"][0] == "C", tiers
        assert tiers["C"] == ("UNRATED", None, 2), tiers
        self.notes.append(f"scorecard tiers A/B/C = {tiers}")
        return accepted_batch

    # ------------------------------------------------------------ QMS
    def seed_containment(self, machine, part, rev_id):
        def hold(qty, lot, reason):
            h = self.call("POST", "/api/v1/containment", "inspector01",
                          expect=(201,), json={
                              "client_event_id": f"uat-{uuid.uuid4().hex}",
                              "machine_id": machine["id"],
                              "part_id": part["id"],
                              "part_revision_id": rev_id,
                              "batch_lot": lot, "qty_initial": qty,
                              "qty_unit": "PCS",
                              "current_location": "UAT Red Cage B2",
                              "reason": reason}).json()
            self.count("containment_holds")
            return h

        open_hold = hold(40, "UAT-LOT-HOLD", "UAT demo open hold")
        r = self.call("GET", f"/api/v1/containment/{open_hold['id']}/tag-pdf",
                      "qe01")
        assert r.content.startswith(b"%PDF-")
        self.count("hold_tag_pdf_verified")

        partial = hold(40, "UAT-LOT-PARTIAL", "UAT demo partial release")
        partial = self.call(
            "POST", f"/api/v1/containment/{partial['id']}/move",
            "inspector01", json={
                "to_location": "UAT Red Cage B3",
                "remarks": "UAT sorting area",
                "client_event_id": f"uat-{uuid.uuid4().hex}",
                "expected_version": partial["version"]}).json()
        partial = self.call(
            "POST", f"/api/v1/containment/{partial['id']}/dispose", "qe01",
            json={"disposition": "PARTIAL_RELEASE", "qty": 15,
                  "remarks": "UAT sorted OK quantity released",
                  "client_event_id": f"uat-{uuid.uuid4().hex}",
                  "expected_version": partial["version"]}).json()
        assert partial["status"] == "PARTIAL_RELEASE", partial
        self.count("containment_partial_release")

        scrap = hold(25, "UAT-LOT-SCRAP", "UAT demo scrap closure")
        scrap = self.call(
            "POST", f"/api/v1/containment/{scrap['id']}/dispose", "qm01",
            json={"disposition": "SCRAP",
                  "remarks": "UAT demo NG remainder scrapped",
                  "client_event_id": f"uat-{uuid.uuid4().hex}",
                  "expected_version": scrap["version"]}).json()
        assert scrap["status"] == "SCRAPPED", scrap
        self.count("containment_scrapped")
        return open_hold

    def ncr(self, machine, part, rev_id, severity, statement):
        n = self.call("POST", "/api/v1/ncr", "qe01", expect=(201,), json={
            "client_event_id": f"uat-{uuid.uuid4().hex}",
            "machine_id": machine["id"], "part_id": part["id"],
            "part_revision_id": rev_id, "severity": severity,
            "problem_statement": statement,
            "containment_summary": "UAT lot quarantined in Red Cage",
            "owner_id": self.users["qe01"]["id"]}).json()
        self.count(f"ncr_{severity.lower()}")
        return n

    def ncr_action(self, ncr_id, action_type, description, complete=False,
                   verify=False):
        a = self.call("POST", f"/api/v1/ncr/{ncr_id}/actions", "qe01",
                      expect=(201,), json={
                          "action_type": action_type,
                          "description": description,
                          "owner_id": self.users["inspector01"]["id"],
                          "due_date": (date.today()
                                       + timedelta(days=30)).isoformat()}
                      ).json()
        if complete:
            a = self.call(
                "POST", f"/api/v1/ncr/actions/{a['id']}/complete",
                "inspector01",
                files={"file": ("uat-proof.jpg", io.BytesIO(
                    self.jpeg("UAT CAPA proof", (40, 120, 60))),
                    "image/jpeg")},
                data={"completion_note": "UAT demo action completed",
                      "client_event_id": f"uat-{uuid.uuid4().hex}"}).json()
            assert a["status"] == "DONE", a
            self.count("ncr_action_photo_proof")
        if verify:
            a = self.call("POST", f"/api/v1/ncr/actions/{a['id']}/verify",
                          "qm01", json={"outcome": "VERIFIED",
                                        "verification_note":
                                            "UAT verified"}).json()
            assert a["status"] == "VERIFIED", a
        return a

    def seed_ncr(self, machine, part, rev_id):
        minor = self.ncr(machine, part, rev_id, "MINOR",
                         "UAT demo minor: label slightly skewed")
        self.ncr_action(minor["id"], "CORRECTION",
                        "UAT re-label the bin")
        self.count("ncr_minor_open")

        def advance(ncr_id, stage, **extra):
            return self.call("PATCH", f"/api/v1/ncr/{ncr_id}/stage", "qe01",
                             json={"stage": stage, **extra}).json()

        def five_whys(ncr_id):
            self.call("PUT", f"/api/v1/ncr/{ncr_id}/five-whys", "qe01",
                      json={"five_whys": [
                          {"level": 1, "question": "Why flash?",
                           "answer": "UAT mould parting line worn",
                           "is_root_cause": False},
                          {"level": 2, "question": "Why worn?",
                           "answer": "UAT insert life exceeded",
                           "is_root_cause": False},
                          {"level": 3, "question": "Why not replaced?",
                           "answer": "UAT no insert-life counter",
                           "is_root_cause": True}]})

        major = self.ncr(machine, part, rev_id, "MAJOR",
                         "UAT demo major: flash on moulded edge")
        for stage in ("D2", "D3", "D4"):
            advance(major["id"], stage)
        five_whys(major["id"])
        advance(major["id"], "D5")
        self.ncr_action(major["id"], "CORRECTIVE",
                        "UAT replace worn mould insert", complete=True)
        advance(major["id"], "D6")
        self.count("ncr_major_mid_workflow")  # effectiveness still pending

        closed = self.ncr(machine, part, rev_id, "MAJOR",
                          "UAT demo closed 8D: short shot")
        for stage in ("D2", "D3", "D4"):
            advance(closed["id"], stage)
        five_whys(closed["id"])
        advance(closed["id"], "D5")
        self.ncr_action(closed["id"], "CORRECTIVE",
                        "UAT correct pack pressure window",
                        complete=True, verify=True)
        advance(closed["id"], "D6")
        advance(closed["id"], "D7")
        eff = self.call("POST", f"/api/v1/ncr/{closed['id']}/effectiveness",
                        "qm01", json={"result": "PASS",
                                      "note": "UAT 3 shifts, zero NG"}).json()
        assert eff["effectiveness_status"] == "PASS", eff
        advance(closed["id"], "D8",
                preventive_summary="UAT control plan updated")
        closed = self.call("POST", f"/api/v1/ncr/{closed['id']}/close",
                           "qm01", json={"closure_note":
                                         "UAT 8D complete"}).json()
        assert closed["status"] == "CLOSED", closed
        self.count("ncr_closed_8d")


    def seed_patrol(self, machines, rev_id):
        cfg = self.call("GET", "/api/v1/patrol/config", "qe01").json()
        self.notes.append(
            f"patrol config is_demo={cfg.get('is_demo')} "
            f"interval={cfg.get('interval_minutes')}m")
        running = machines[:3]
        for m in running:
            self.call("PUT",
                      f"/api/v1/patrol/machines/{m['id']}/running-status",
                      "inspector01", json={"status": "RUNNING",
                                           "note": "UAT sandbox running"})
        for m in machines[3:6]:  # idle machines: zero false missed alarms
            self.call("PUT",
                      f"/api/v1/patrol/machines/{m['id']}/running-status",
                      "inspector01", json={"status": "IDLE",
                                           "note": "UAT sandbox idle"})
        self.count("patrol_machines_running", len(running))
        board = self.call("GET", "/api/v1/patrol/board", "qe01").json()
        due = None
        for row in board["machines"]:
            for slot in row["slots"]:
                if slot["status"] == "DUE":
                    due = slot
                    break
            if due:
                break
        if due:
            started = self.call("POST", f"/api/v1/patrol/{due['id']}/start",
                                "inspector01", expect=(201,), json={
                                    "part_revision_id": rev_id,
                                    "batch_lot": "UAT-PATROL-LOT"}).json()
            insp = self.call(
                "GET", f"/api/v1/inspections/{started['inspection_id']}",
                "inspector01").json()
            _, sub = self.fill_inspection("inspector01", insp, grade="A")
            if sub["status"] == "UNDER_REVIEW":
                self.call("POST", f"/api/v1/inspections/{insp['id']}/reviews",
                          "qe01", json={"action": "APPROVE",
                                        "comment": "UAT patrol verified"})
                sub = {**sub, "status": "APPROVED"}
            self.notes.append(
                f"patrol slot completed via inspection "
                f"status={sub['status']} kind={insp.get('inspection_kind')}")
            self.count("patrol_completed")
        else:
            self.notes.append("no DUE patrol slot at seed time "
                              "(UPCOMING slots only)")
        board = self.call("GET", "/api/v1/patrol/board", "qe01").json()
        self.notes.append(f"patrol board summary={board['summary']} "
                          f"active_shift={board.get('active_shift')}")

    def seed_changeover(self, machines, part, rev_id, part2, rev2_id):
        def create(machine):
            co = self.call("POST", "/api/v1/changeovers", "inspector01",
                           expect=(201,), json={
                               "client_event_id": f"uat-{uuid.uuid4().hex}",
                               "machine_id": machine["id"],
                               "from_part_id": part["id"],
                               "from_part_rev_id": rev_id,
                               "to_part_id": part2["id"],
                               "to_part_rev_id": rev2_id}).json()
            self.count("changeovers")
            return co

        draft = create(machines[0])
        self.count("changeover_draft")

        blocked = create(machines[1])
        wrong = self.c.post(
            f"/api/v1/changeovers/{blocked['id']}/verify-barcode",
            headers=self.h["inspector01"],
            json={"barcode": f"{part['part_number']}|A",
                  "expected_version": blocked["version"]})
        assert wrong.status_code == 422, wrong.text[:300]
        self.count("changeover_part_mixing_rejected")
        blocked = self.call("GET", f"/api/v1/changeovers/{blocked['id']}",
                            "qe01").json()
        blocked = self.call("POST",
                            f"/api/v1/changeovers/{blocked['id']}/block",
                            "qe01", json={
                                "reason": "UAT demo: old-part label found",
                                "expected_version": blocked["version"]}
                            ).json()
        assert blocked["status"] == "BLOCKED", blocked
        self.count("changeover_blocked")

        cleared = create(machines[2])
        cleared = self.call(
            "PATCH", f"/api/v1/changeovers/{cleared['id']}/checks",
            "inspector01", json={
                "old_stock_removed": True, "bins_labels_purged": True,
                "mould_tool_verified": True, "material_verified": True,
                "poka_yoke_checked": True,
                "checks_remarks": "UAT demo line clearance",
                "expected_version": cleared["version"]}).json()
        cleared = self.call(
            "POST", f"/api/v1/changeovers/{cleared['id']}/verify-barcode",
            "inspector01", json={
                "barcode": f"{part2['part_number']}|A",
                "expected_version": cleared["version"]}).json()
        assert cleared["barcode_match_ok"], cleared
        for kind, color in (("EMPTY_LINE", (50, 90, 50)),
                            ("NEW_LABEL", (50, 50, 120))):
            cleared = self.call(
                "POST", f"/api/v1/changeovers/{cleared['id']}/photos",
                "inspector01", expect=(201,),
                data={"photo_kind": kind,
                      "expected_version": str(cleared["version"])},
                files={"file": (f"uat-{kind.lower()}.jpg", io.BytesIO(
                    self.jpeg(f"UAT {kind}", color)), "image/jpeg")}).json()
            self.count("changeover_proof_photos")
        cleared = self.call("POST",
                            f"/api/v1/changeovers/{cleared['id']}/clear",
                            "qm01", json={
                                "remarks": "UAT line verified",
                                "expected_version": cleared["version"]}
                            ).json()
        assert cleared["status"] == "CLEARED", cleared
        self.count("changeover_cleared")
        return draft

    def seed_gauges(self):
        today = date.today()
        specs = [("UAT-G-001", "UAT Micrometer (DEMO)", 180),
                 ("UAT-G-002", "UAT Vernier expiring (DEMO)", 10),
                 ("UAT-G-003", "UAT Bore gauge expired (DEMO)", -10)]
        for code, name, due_in in specs:
            g = self.call("POST", "/api/v1/gauges", "qm01", expect=(201,),
                          json={"code": code, "name": name,
                                "gauge_type": "Micrometer",
                                "serial_number": f"UAT-SN-{code[-3:]}",
                                "range_min": 0, "range_max": 25,
                                "range_unit": "mm", "resolution": 0.001,
                                "resolution_unit": "mm", "is_active": True,
                                "certificate_number": f"UAT-CERT-{code[-3:]}",
                                "last_calibration_date":
                                    (today - timedelta(days=30)).isoformat(),
                                "calibration_due_date":
                                    (today + timedelta(days=due_in)).isoformat(),
                                "calibrated_by": "UAT Demo Calibration Lab"}
                          ).json()
            records = self.call("GET", f"/api/v1/gauges/{g['id']}/calibrations",
                                "qm01").json()
            rec = records[0]
            r = self.call(
                "POST",
                f"/api/v1/gauges/{g['id']}/calibrations/{rec['id']}/certificate",
                "qm01", files={"file": ("uat-calibration.pdf", io.BytesIO(
                    self.pdf("UAT Calibration Certificate (DEMO)", [
                        f"Gauge: {code} {name}",
                        f"Due: {(today + timedelta(days=due_in)).isoformat()}",
                        "Synthetic sandbox document."])),
                    "application/pdf")}).json()
            assert r["certificate"]["sha256"], r
            self.count("gauges_with_certificate")

    # ------------------------------------------------------------ main flow
    def run(self):
        self.login("admin")
        self.login("inspector01")
        self.login("qe01")
        self.login("qm01")
        self.login("store01")
        self.login("qe02", "QUALITY_ENGINEER")
        self.login("qm02", "QUALITY_MANAGER")
        self.login("inspector02", "INSPECTOR")

        existing = self.call(
            "GET", "/api/v1/sqm/suppliers?q=UAT%20Supplier&page_size=5",
            "qe01").json()
        rows = existing["data"] if isinstance(existing, dict) else existing
        if rows:
            self.notes.append("already seeded (UAT suppliers exist); "
                              "verify-only, use --reset to rebuild")
            return False

        machines = self.call("GET", "/api/v1/machines?page_size=200",
                             "inspector01").json()
        machines = machines["data"] if isinstance(machines, dict) else machines
        machines = [m for m in machines if m.get("is_active", True)]
        assert len(machines) >= 10, len(machines)
        by_code = {m["code"]: m for m in machines}
        m_valid = by_code.get("MLD-01", machines[0])
        m_quar = by_code.get("MLD-02", machines[1])
        m_co = by_code.get("MLD-03", machines[2])
        m_block = by_code.get("MLD-04", machines[3])
        m_patrol = [by_code.get(c, machines[i]) for i, c in
                    enumerate(("MLD-05", "MLD-06", "MLD-07",
                               "MLD-08", "MLD-09", "MLD-10"))]

        def part(number, name):
            found = self.call("GET", f"/api/v1/parts?q={number}",
                              "admin").json()
            rows = found["data"] if isinstance(found, dict) else found
            for row in rows:
                if row["part_number"] == number:
                    rev = next(r for r in row["revisions"]
                               if r.get("is_current", True))
                    return row, rev["id"]
            p = self.call("POST", "/api/v1/parts", "admin", expect=(201,),
                          json={"part_number": number, "name": name,
                                "revision_code": "A"}).json()
            self.count("parts_created")
            return p, p["revisions"][0]["id"]

        part1, rev1 = part("UAT-PN-0001", "UAT Housing (DEMO)")
        part2, rev2 = part("UAT-PN-0002", "UAT Cover (DEMO)")

        policy = self.call("GET", "/api/v1/fpa-triggers/validity-policy",
                           "qe01").json()
        self.notes.append(f"validity policy is_demo={policy.get('is_demo')} "
                          f"hours={policy.get('validity_hours')}")

        # SQM first: accepted lot feeds the VALID release-gate FPA.
        accepted_batch = self.seed_sqm(part1["id"])

        # Core FPA states.
        insp_ok, approved = self.make_fpa(
            m_valid["id"], rev1, accepted_batch["internal_lot_code"],
            grade="A", material_batch_id=accepted_batch["id"])
        if approved["status"] == "UNDER_REVIEW":
            # Fresh demo rules route Grade A to QE review; approve honestly.
            rev = self.call("POST",
                            f"/api/v1/inspections/{insp_ok['id']}/reviews",
                            "qe01", json={"action": "APPROVE",
                                          "comment": "UAT verified"}).json()
            assert rev["to_status"] == "APPROVED", rev
            approved = {**approved, "status": "APPROVED"}
        self.count("fpa_approved")
        _, rejected = self.make_fpa(m_quar["id"], rev1, "UAT-LOT-NG",
                                    grade="A", ng=True)
        assert rejected["status"] == "REJECTED", rejected
        self.count("fpa_rejected")
        _, review = self.make_fpa(m_co["id"], rev1, "UAT-LOT-REVIEW",
                                  grade="B")
        assert review["status"] == "UNDER_REVIEW", review
        self.count("fpa_under_review")
        draft = self.call("POST", "/api/v1/inspections", "inspector01",
                          expect=(201,), json={
                              "machine_id": m_block["id"],
                              "part_revision_id": rev1,
                              "batch_lot": "UAT-LOT-DRAFT"}).json()
        self.count("fpa_draft")

        # Production change -> FPA_REQUIRED / blocked release.
        change = self.call("POST", "/api/v1/production-changes",
                           "inspector01", expect=(201,), json={
                               "client_event_id": f"uat-{uuid.uuid4().hex}",
                               "machine_id": m_block["id"],
                               "part_id": part1["id"],
                               "part_revision_id": rev1,
                               "batch_lot": "UAT-LOT-CHANGE",
                               "change_types": ["PROCESS"],
                               "previous_process": "UAT-OLD",
                               "new_process": "UAT-NEW",
                               "reason": "UAT demo process change",
                               "operator_name": "UAT Operator",
                               "shift_name": "Shift A"}).json()
        assert change.get("fpa_required"), change
        self.count("production_change_fpa_required")

        # Containment on its own machine -> QUARANTINED gate state.
        self.seed_containment(m_quar, part1, rev1)
        self.seed_ncr(m_quar, part1, rev1)
        # Changeover draft on m_co -> CHANGEOVER_OPEN (review FPA there
        # too; changeover state outranks FPA_REQUIRED in the gate).
        self.seed_changeover([m_co, m_block,
                             by_code.get('MLD-11', machines[10])],
                             part1, rev1, part2, rev2)
        self.seed_patrol(m_patrol, rev1)
        self.seed_gauges()
        return True

    def verify(self):
        chain = self.call("GET", "/api/v1/audit-logs/verify-chain",
                          "admin").json()
        assert chain["ok"] is True and chain["first_broken"] is None, chain
        self.count("audit_chain_ok")
        status = self.call("GET", "/api/v1/fpa-triggers/release-status",
                           "qe01").json()
        states = {}
        for row in status["data"]:
            states[row["state"]] = states.get(row["state"], 0) + 1
        self.notes.append(f"release-status states across "
                          f"{len(status['data'])} machines: {states}")
        for needed in ("VALID", "QUARANTINED", "CHANGEOVER_OPEN",
                       "FPA_REQUIRED"):
            assert states.get(needed, 0) >= 1, (needed, states)
        self.notes.append(
            "EXPIRING_SOON/EXPIRED need an approval aged past the DEMO "
            "24h validity (or a QM policy change); not faked here. "
            "Literal BLOCKED is verified via release-gate on the pending "
            "IQC lot / incomplete key in the smoke chain.")
        return states


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--reset", action="store_true",
                        help="recreate the sandbox DB + storage from scratch")
    args = parser.parse_args(argv)

    problems = guard_violations(os.environ) + sandbox_path_violations()
    if problems:
        for p in problems:
            print(f"REFUSING TO RUN: {p}", file=sys.stderr)
        return 2

    before = fingerprint(REAL_DB)
    password = os.environ.get("UAT_PASSWORD") or DEFAULT_UAT_PASSWORD
    # Env MUST be set before prepare_sandbox(): alembic/env.py imports
    # app.database, which caches Settings/engine at import time.
    os.environ.update({
        "APP_ENV": "development",
        "DATABASE_URL": f"sqlite:///{SANDBOX_DB}",
        "STORAGE_DIR": str(SANDBOX_STORAGE),
        "SEED_DEMO_USERS": "1",
        "DEMO_USER_PASSWORD": INITIAL_DEMO_PASSWORD,
    })
    os.environ.pop("AUTO_CREATE_SCHEMA", None)
    how = prepare_sandbox(args.reset)
    sys.path.insert(0, str(BACKEND))
    from fastapi.testclient import TestClient
    from app.main import app

    with TestClient(app) as client:
        seeder = Seeder(client, password)
        seeded = seeder.run()
        states = seeder.verify()

    after = fingerprint(REAL_DB)
    assert before == after, "backend/fpa.db changed during seeding!"
    print("\n================ UAT SANDBOX READY ================")
    print(f"DB build      : {how}")
    print(f"Sandbox DB    : {SANDBOX_DB}")
    print(f"Sandbox files : {SANDBOX_STORAGE}")
    print(f"backend/fpa.db: untouched (sha256 "
          f"{(after[2][:12] + '...') if after else 'absent'})")
    print(f"Seeded now    : {seeded}")
    print("\nSeeded counts:")
    for key in sorted(seeder.counts):
        print(f"  {key:<38} {seeder.counts[key]}")
    print("\nNotes:")
    for note in seeder.notes:
        print(f"  - {note}")
    print("\nLogins (password in $UAT_PASSWORD, sandbox default if unset):")
    print("  admin / inspector01 / inspector02 / qe01 / qe02 / "
          "qm01 / qm02 / store01")
    print("\nStart:  scripts\\start_uat_sandbox.ps1   (Windows)")
    print("Web   :  http://localhost:5173   (npm --prefix web run dev)")
    print("TV    :  http://localhost:5173/tv")
    print("Mobile:  npx expo start --clear   (server http://<LAN-IP>:8000/api/v1)")
    print("Switch back: stop the sandbox backend and start normally; "
          "backend/fpa.db was never modified.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except AssertionError as exc:
        print(f"\nSEED FAILED: {exc}", file=sys.stderr)
        sys.exit(1)
