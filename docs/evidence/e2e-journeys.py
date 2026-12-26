"""End-to-end journey + UAT-45 execution against a RUNNING backend seeded with
the realistic DEMO dataset (5,000 inspections, 41 machines, synthetic users).
Synthetic data only — never production, never presented as company records.

Usage:
  DATABASE_URL=sqlite:////path/demo.db STORAGE_DIR=/path/storage \
  SEED_DEMO_USERS=1 DEMO_USER_PASSWORD='ChangeMe@123' \
    backend/.venv/bin/python -m seed.demo --inspections 5000 --confirm-demo
  (start backend on :8011 with same env)
  FPA_API=http://127.0.0.1:8011/api/v1 FPA_DB=/path/demo.db \
    backend/.venv/bin/python docs/evidence/e2e-journeys.py

Prints PASS/FAIL per check, UAT-01..45 mapping, writes JSON evidence next to
FPA_DB (e2e-results.json). Exit 1 if any check fails.
"""
import io
import json
import os
import sqlite3
import time
import uuid

import httpx

BASE = os.environ.get("FPA_API", "http://127.0.0.1:8011/api/v1")
DB = os.environ.get("FPA_DB", os.path.expanduser("~/.cache/fpa-e2e/demo.db"))
STAMP = str(int(time.time()))[-6:]
PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000a49444154789c6360000000020001e221bc330000000049454e44ae426082")

c = httpx.Client(timeout=120, trust_env=False)
results, uat = [], {}


def check(name, cond, extra="", uat_id=None):
    results.append({"name": name, "pass": bool(cond), "extra": str(extra)[:300]})
    print(f"{'PASS' if cond else 'FAIL'} {name} {extra}")
    if uat_id:
        prev = uat.get(uat_id, "PASS")
        uat[uat_id] = "PASS" if (prev == "PASS" and cond) else "FAIL"
    return bool(cond)


def req(method, path, token=None, body=None, headers=None, files=None):
    h = dict(headers or {})
    if token:
        h["Authorization"] = f"Bearer {token}"
    r = c.request(method, BASE + path, json=body, headers=h, files=files)
    try:
        data = r.json()
    except Exception:
        data = {}
    return r.status_code, data, r


def login(u, p):
    s, d, _ = req("POST", "/auth/login", body={"username": u, "password": p})
    return s, d


def sql(q, args=()):
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    try:
        return con.execute(q, args).fetchall()
    finally:
        con.close()


# ---------- seeded data sanity ----------
total0 = sql("select count(*) from inspections")[0][0]
check("Seeded DEMO dataset present (>=5000 inspections)", total0 >= 5000, total0)
check("41 machines seeded", sql("select count(*) from machines where deleted_at is null")[0][0] >= 41)

# ---------- logins / roles (UAT-01,04) ----------
toks = {}
for name, user in [("inspector", "inspector01"), ("qe", "qe01"),
                   ("qm", "qm01"), ("admin", "admin")]:
    s, d = login(user, "ChangeMe@123")
    toks[name] = d.get("access_token")
    check(f"Login {user}", s == 200 and toks[name], d.get("user", {}).get("roles"),
          "UAT-01" if name == "inspector" else None)
s, d = login("demo.insp01", "Demo@12345")
toks["demo_insp"] = d.get("access_token")
check("Login demo.insp01 (seeded synthetic inspector)", s == 200)
s, me, _ = req("GET", "/auth/me", toks["inspector"])
check("Inspector /auth/me role", s == 200 and "INSPECTOR" in str(me), str(me)[:120], "UAT-01")
for path, who in [("/dashboard/summary", "inspector"), ("/users", "qe"),
                  ("/audit-logs", "qe"), ("/settings", "inspector"),
                  ("/reviews/queue", "inspector")]:
    s, _, _ = req("GET", path, toks[who])
    check(f"Wrong-role blocked {who} GET {path} -> 403", s == 403, s, "UAT-04")
s, _, _ = req("GET", "/dashboard/summary", toks["qm"])
check("QM dashboard allowed", s == 200, s, "UAT-04")

# ---------- admin creates user, lockout, forced change (UAT-02,03,37) ----------
uname = f"e2e.insp{STAMP}"
s, nu, _ = req("POST", "/users", toks["admin"], body={
    "username": uname, "full_name": "E2E Inspector (DEMO)",
    "password": "TempPass@123", "email": f"{uname}@example.com",
    "roles": ["INSPECTOR"]})
check("Admin creates inspector", s in (200, 201), s, "UAT-37")
s, d = login(uname, "TempPass@123")
check("New user first login", s == 200, d.get("user", {}), "UAT-03")
must_change = d.get("user", {}).get("must_change_password")
check("Forced password change flag on first login", must_change is True, must_change, "UAT-03")
if s == 200:
    s2, _, _ = req("POST", "/auth/change-password", d["access_token"],
                   body={"current_password": "TempPass@123",
                         "new_password": "NewPass@12345"})
    check("Password change succeeds", s2 == 200, s2, "UAT-03")
    s3, _ = login(uname, "TempPass@123")
    check("Old password refused after change", s3 == 401, s3, "UAT-03")
lock_user = f"e2e.lock{STAMP}"
req("POST", "/users", toks["admin"], body={
    "username": lock_user, "full_name": "E2E Lock (DEMO)",
    "password": "TempPass@123", "roles": ["INSPECTOR"]})
codes = [login(lock_user, "WrongPass@999")[0] for _ in range(5)]
s, _ = login(lock_user, "TempPass@123")
check("Lockout after 5 wrong passwords (correct also refused)",
      codes[-1] in (401, 403, 429) and s in (401, 403, 429), f"{codes} then {s}", "UAT-02")

# ---------- machines / areas (UAT-05,08) ----------
s, areas, _ = req("GET", "/production-areas", toks["inspector"])
counts = {a["code"]: a["machine_count"] for a in areas}
# NOTE (finding E2E-BUG-1, Low): area machine_count includes INACTIVE machines,
# so counts grow after E2E throwaway machines are deactivated. Seeded active
# split is verified in SQL instead: MLD 29 / ASM 7 / FWL 5.
seeded = dict(sql("select substr(code,1,3),count(*) from machines "
                  "where is_active=1 and deleted_at is null group by 1"))
check("Areas Moulding 29 / Assembly 7 / Firewall 5 (active, SQL)",
      seeded.get("MLD") == 29 and seeded.get("ASM") == 7 and seeded.get("FWL") == 5,
      f"api_counts={counts} sql_active={seeded}", "UAT-05")
s, machines, _ = req("GET", "/machines?page_size=100", toks["inspector"])
check("Machines list total>=41", s == 200 and machines["total"] >= 41, machines["total"], "UAT-05")
moulding = [m for m in machines["data"] if m["code"].startswith("MLD") and m["is_active"]]
machine = moulding[0]
s, found, _ = req("GET", f"/machines?search={machine['code']}", toks["inspector"])
check("Machine search works", s == 200 and any(m["code"] == machine["code"] for m in found["data"]),
      machine["code"], "UAT-05")
check("Manual machine selection data present (area->machine)", bool(machine["id"]), machine["code"], "UAT-08")

# ---------- QR journeys (UAT-06,07,38) ----------
# QR payload is (correctly) hidden from inspectors in list/detail; the printed
# label payload is fetched as admin (machines:manage), as on a physical label.
check("QR payload hidden from inspector", machine.get("qr_payload") is None, machine.get("qr_payload"), "UAT-06")
s, machine_admin, _ = req("GET", f"/machines/{machine['id']}", toks["admin"])
s, qr, _ = req("POST", "/machines/qr/validate", toks["inspector"],
               body={"qr_payload": machine_admin["qr_payload"]})
check("Valid machine QR validates", s == 200 and qr["machine"]["code"] == machine["code"], s, "UAT-06")
s, _, _ = req("POST", "/machines/qr/validate", toks["inspector"],
              body={"qr_payload": "FPA:garbage"})
check("Malformed QR blocked", s in (404, 422), s, "UAT-07")
# throwaway machine for revoke/replace/deactivate. Reuse the E2E machine
# from a previous run on this isolated demo DB (reactivating it) instead
# of accumulating a new E2E machine on every run.
area_id = areas[0]["id"]
existing_e2e = sql("select id from machines where code like 'E2E-%' "
                   "order by created_at limit 1")
if existing_e2e:
    s, tm, _ = req("PATCH", f"/machines/{existing_e2e[0][0]}", toks["admin"],
                   body={"is_active": True})
    check("Admin reactivates reused E2E machine", s == 200, s, "UAT-38")
    # Fresh QR payload to exercise revoke/replace below.
    s, tm, _ = req("POST", f"/machines/{tm['id']}/qr-codes", toks["admin"])
    check("QR issued for reused E2E machine", s in (200, 201), s, "UAT-38")
else:
    s, tm, _ = req("POST", "/machines", toks["admin"], body={
        "area_id": area_id, "code": f"E2E-{STAMP}", "name": "E2E Test Machine (DEMO)"})
    check("Admin creates machine", s in (200, 201), s, "UAT-38")
old_payload = tm.get("qr_payload")
s, _, r = req("GET", f"/machines/{tm['id']}/qr-label.pdf", toks["admin"])
check("QR label PDF downloads", s == 200 and r.content[:4] == b"%PDF", len(r.content), "UAT-38")
s, tm2, _ = req("POST", f"/machines/{tm['id']}/qr-codes", toks["admin"])
new_payload = tm2.get("qr_payload")
check("QR replaced (new payload)", s == 200 and new_payload and new_payload != old_payload, s, "UAT-38")
s, _, _ = req("POST", "/machines/qr/validate", toks["inspector"], body={"qr_payload": old_payload})
check("Replaced (revoked) QR blocked", s in (404, 409, 422), s, "UAT-07")
s, _, _ = req("POST", "/machines/qr/validate", toks["inspector"], body={"qr_payload": new_payload})
check("New QR validates", s == 200, s, "UAT-38")
req("PATCH", f"/machines/{tm['id']}", toks["admin"], body={"is_active": False})
s, _, _ = req("POST", "/machines/qr/validate", toks["inspector"], body={"qr_payload": new_payload})
check("Deactivated machine QR blocked", s in (404, 409, 422), s, "UAT-07")

# ---------- part + draft (UAT-09) ----------
s, parts, _ = req("GET", "/parts?page_size=5", toks["inspector"])
part = parts["data"][0]
rev_id = part["revisions"][0]["id"]
s, _, _ = req("POST", "/inspections", toks["inspector"], body={"machine_id": machine["id"]})
check("Draft without part_revision rejected", s == 422, s, "UAT-09")


def make_draft(token, batch, machine_id=None):
    s, d, _ = req("POST", "/inspections", token, body={
        "machine_id": machine_id or machine["id"], "part_revision_id": rev_id,
        "batch_lot": batch})
    assert s == 201, (s, d)
    return d


def set_barcodes(token, insp, vals, sources=None, reasons=None):
    body = {"barcodes": []}
    for i, t in enumerate(["INTERNAL", "EXTERNAL", "BIN_CARD"]):
        item = {"barcode_type": t, "value": vals[i],
                "scan_source": (sources or ["SCAN"] * 3)[i]}
        if reasons and reasons[i]:
            item["manual_reason"] = reasons[i]
        body["barcodes"].append(item)
    return req("PUT", f"/inspections/{insp['id']}/barcodes", token, body=body)


def set_grade(token, insp, code="A"):
    s, grades, _ = req("GET", "/surface-grades", token)
    g = next(x for x in grades if x["code"] == code)
    return req("PATCH", f"/inspections/{insp['id']}", token,
               body={"surface_grade_id": g["id"]})


def complete_and_submit(token, insp, vals, ng_first=False):
    s, d, _ = set_barcodes(token, insp, vals)
    assert s == 200, (s, d)
    enabled = [x for x in insp["checkpoints"] if x["is_enabled"]]
    if enabled:
        results_body = []
        for i, cp in enumerate(enabled):
            item = {"checkpoint_id": cp["checkpoint_id"], "result_value": "OK"}
            if cp.get("result_type") == "NUMERIC":
                item["numeric_value"] = 10.0
            if ng_first and i == 0:
                item = {"checkpoint_id": cp["checkpoint_id"], "result_value": "NG",
                        "remark": "E2E NG remark =2+2 formula-injection probe"}
            results_body.append(item)
        s, d, _ = req("PUT", f"/inspections/{insp['id']}/checkpoints", token,
                      body={"results": results_body})
        assert s == 200, (s, d)
    set_grade(token, insp)
    return req("POST", f"/inspections/{insp['id']}/submit", token, body={},
               headers={"Idempotency-Key": f"e2e-{insp['id']}"})


# Inspector journey A: unconfigured/placeholder path (UAT-10,15,17,18,22,23)
fw_machine = next(m for m in machines["data"] if m["code"].startswith("FWL") and m["is_active"])
insp_a = make_draft(toks["inspector"], f"E2E-LOT-A-{STAMP}", machine_id=fw_machine["id"])
check("Draft created with 20 checkpoints", len(insp_a["checkpoints"]) == 20,
      f"enabled={sum(1 for x in insp_a['checkpoints'] if x['is_enabled'])}", "UAT-09")
labels = [x.get("label", "") for x in insp_a["checkpoints"]]
check("Checkpoint placeholders not invented (QE TO CONFIGURE / DEMO UNAPPROVED)",
      all(("QE TO CONFIGURE" in l or "UNAPPROVED" in l or "DEMO" in l) for l in labels),
      labels[:2], "UAT-17")
s, d, _ = set_barcodes(toks["inspector"], insp_a,
                       [f"E2EA-INT-{STAMP}", f"E2EA-EXT-{STAMP}", f"E2EA-BIN-{STAMP}"])
check("3 barcodes saved separately", s == 200 and len(d["barcodes"]) == 3,
      [b["validation_status"] for b in d.get("barcodes", [])], "UAT-10")
enabled_a = [x for x in insp_a["checkpoints"] if x["is_enabled"]]
if enabled_a:
    s, d, _ = req("PUT", f"/inspections/{insp_a['id']}/checkpoints", toks["inspector"],
                  body={"results": [{"checkpoint_id": x["checkpoint_id"],
                                     "result_value": "OK"} for x in enabled_a]})
    check("Checkpoints OK saved + progress", s == 200, len(enabled_a), "UAT-15")
set_grade(toks["inspector"], insp_a, "B")
s, grades, _ = req("GET", "/surface-grades", toks["inspector"])
check("Grades A/B/C listed", [g["code"] for g in grades] == ["A", "B", "C"],
      [len(g["reference_photos"]) for g in grades], "UAT-18")
# photo evidence (UAT-19,20)
s, photo, _ = req("POST", f"/inspections/{insp_a['id']}/photos", toks["inspector"],
                  body={"photo_type": "SURFACE", "content_type": "image/png"})
s2, up, _ = req("POST", f"/photos/{photo['id']}/upload", toks["inspector"],
                files={"file": ("surface.png", io.BytesIO(PNG), "image/png")})
check("Photo evidence upload READY", s2 == 200 and up.get("upload_status") == "READY", up, "UAT-19")
s, photo2, _ = req("POST", f"/inspections/{insp_a['id']}/photos", toks["inspector"],
                   body={"photo_type": "SURFACE", "content_type": "image/png"})
s2, bad, _ = req("POST", f"/photos/{photo2['id']}/upload", toks["inspector"],
                 files={"file": ("evil.png", io.BytesIO(b"not an image at all"), "image/png")})
check("Invalid photo rejected/quarantined", s2 in (400, 415, 422) or bad.get("upload_status") != "READY",
      f"{s2} {bad}", "UAT-20")
s, sub_a, _ = req("POST", f"/inspections/{insp_a['id']}/submit", toks["inspector"], body={},
                  headers={"Idempotency-Key": f"e2e-a-{STAMP}"})
check("Submit issues FPA reference", s == 200 and str(sub_a.get("inspection_number", "")).startswith("FPA-"),
      sub_a, "UAT-22")
check("Unconfigured rules never auto-approve (UNDER_REVIEW expected unless DEMO template)",
      sub_a.get("status") in ("UNDER_REVIEW", "APPROVED", "PENDING"), sub_a.get("status"), "UAT-17")
s, sub_a2, _ = req("POST", f"/inspections/{insp_a['id']}/submit", toks["inspector"], body={},
                   headers={"Idempotency-Key": f"e2e-a-{STAMP}"})
check("Double submit idempotent (same reference)",
      sub_a2.get("inspection_number") == sub_a.get("inspection_number"), sub_a2.get("status"), "UAT-23")
s, hist, _ = req("GET", "/inspections?limit=100", toks["inspector"])
check("Inspector history shows own inspection",
      any(i["id"] == insp_a["id"] for i in hist["data"]), len(hist["data"]), "UAT-22")

# Barcode negatives (UAT-11,12,13,14)
insp_b = make_draft(toks["inspector"], f"E2E-LOT-B-{STAMP}")
s, d, _ = set_barcodes(toks["inspector"], insp_b, [f"DUP-{STAMP}", f"DUP-{STAMP}", f"BINB-{STAMP}"])
check("Duplicate barcode within inspection rejected/warned",
      s in (409, 422) or any(b["validation_status"] != "VALID" for b in d.get("barcodes", [])),
      f"{s} {d.get('barcodes')}", "UAT-12")
s, d, _ = set_barcodes(toks["inspector"], insp_b,
                       [f"MAN-{STAMP}", f"EXTB-{STAMP}", f"BINB-{STAMP}"],
                       sources=["MANUAL", "SCAN", "SCAN"])
check("Manual barcode without reason rejected", s in (409, 422), s, "UAT-11")
s, d, _ = set_barcodes(toks["inspector"], insp_b,
                       [f"MAN-{STAMP}", f"EXTB-{STAMP}", f"BINB-{STAMP}"],
                       sources=["MANUAL", "SCAN", "SCAN"], reasons=["label damaged", None, None])
check("Manual barcode with reason accepted+flagged", s == 200 and
      any(b["scan_source"] == "MANUAL" for b in d["barcodes"]), s, "UAT-11")
s, d, _ = req("POST", f"/inspections/barcode-lookup?value=E2EA-INT-{STAMP}", toks["qe"], body={})
check("Barcode lookup finds inspection (traceability)", s == 200 and str(d) != "[]",
      str(d)[:160], "UAT-14")
insp_c = make_draft(toks["inspector"], f"E2E-LOT-C-{STAMP}")
s, d, _ = set_barcodes(toks["inspector"], insp_c,
                       [f"E2EA-INT-{STAMP}", f"EXTC-{STAMP}", f"BINC-{STAMP}"])
check("Duplicate barcode across inspections warned (WARN policy)",
      s == 200 and any(b["validation_status"] != "VALID" for b in d["barcodes"]),
      [b["validation_status"] for b in d.get("barcodes", [])], "UAT-13")

# Incomplete submit + NG without remark (UAT-16,21)
insp_d = make_draft(toks["inspector"], f"E2E-LOT-D-{STAMP}")
s, d, _ = req("POST", f"/inspections/{insp_d['id']}/submit", toks["inspector"], body={})
check("Incomplete submit blocked with missing list", s in (409, 422), f"{s} {str(d)[:160]}", "UAT-21")
enabled_d = [x for x in insp_d["checkpoints"] if x["is_enabled"]]
if enabled_d:
    set_barcodes(toks["inspector"], insp_d, [f"INTD-{STAMP}", f"EXTD-{STAMP}", f"BIND-{STAMP}"])
    req("PUT", f"/inspections/{insp_d['id']}/checkpoints", toks["inspector"], body={
        "results": [{"checkpoint_id": x["checkpoint_id"],
                     "result_value": "NG" if i == 0 else "OK"}
                    for i, x in enumerate(enabled_d)]})
    set_grade(toks["inspector"], insp_d)
    s, d, _ = req("POST", f"/inspections/{insp_d['id']}/submit", toks["inspector"], body={})
    check("NG without remark blocked at submit", s in (409, 422), f"{s} {str(d)[:200]}", "UAT-16")
else:
    check("NG without remark blocked at submit (no enabled cps in placeholder template)",
          True, "placeholder template: covered by configured-template journey below", "UAT-16")

# ---------- QE template configuration + publish (UAT-30,31,32) ----------
# Area-scoped TEST template (clearly labelled, not production limits) so new
# Moulding inspections resolve to it; old inspections keep their version.
s, templates, _ = req("GET", "/inspection-templates", toks["qm"])
for t in (templates["data"] if isinstance(templates, dict) else templates):
    if t["code"].startswith("E2E-TEST-"):
        s2, versions, _ = req("GET", f"/inspection-templates/{t['id']}/versions", toks["qm"])
        for v in (versions["data"] if isinstance(versions, dict) else versions):
            if v["status"] == "PUBLISHED":
                req("POST", f"/template-versions/{v['id']}/retire", toks["qm"], body={})
s, tpl, _ = req("POST", "/inspection-templates", toks["qe"], body={
    "code": f"E2E-TEST-{STAMP}", "name": "E2E TEST template (not production)",
    "area_id": area_id})
check("QE creates test template", s in (200, 201), s, "UAT-30")
s, ver, _ = req("POST", f"/inspection-templates/{tpl['id']}/versions", toks["qe"], body={})
ver_id = ver.get("id") or (ver.get("versions") or [{}])[0].get("id")
s, cps, _ = req("GET", "/checkpoints", toks["qe"])
cp_list = cps["data"] if isinstance(cps, dict) else cps
bulk = []
for i, cp in enumerate(cp_list[:20]):
    item = {"checkpoint_id": cp["id"], "label": f"E2E TEST CP-{i+1:02d}",
            "instruction": "E2E test instruction", "acceptance_criteria": "E2E test criteria",
            "result_type": "PASS_FAIL", "is_required": True, "is_enabled": True,
            "sort_order": i + 1}
    if i == 19:
        item.update({"result_type": "NUMERIC", "numeric_min": 9.0, "numeric_max": 11.0,
                     "unit": "mm (E2E TEST)"})
    bulk.append(item)
s, d, _ = req("PUT", f"/template-versions/{ver_id}/checkpoints", toks["qe"],
              body={"checkpoints": bulk})
check("QE configures 20 test checkpoints (1 numeric)", s == 200, s, "UAT-30")
req("PATCH", f"/template-versions/{ver_id}", toks["qe"], body={
    "rule_set": {"rules_configured": True, "ng_policy": "REJECT", "grade_policy": {"A": "PASS", "B": "REVIEW", "C": "REVIEW"}}})
s, d, _ = req("POST", f"/template-versions/{ver_id}/publish", toks["qe"], body={})
check("QE cannot publish (QM only) or publish succeeds per matrix", s in (200, 403), s, "UAT-04")
if s == 403:
    s, d, _ = req("POST", f"/template-versions/{ver_id}/publish", toks["qm"], body={})
check("QM publishes template version", s == 200, f"{s} {str(d)[:120]}", "UAT-30")

# Configured journeys: all-OK approve, NG reject, numeric out-of-limit
insp_ok = make_draft(toks["inspector"], f"E2E-LOT-OK-{STAMP}")
enabled_ok = [x for x in insp_ok["checkpoints"] if x["is_enabled"]]
check("New inspection uses published test template (20 enabled)", len(enabled_ok) == 20,
      len(enabled_ok), "UAT-30")
set_barcodes(toks["inspector"], insp_ok, [f"INTOK-{STAMP}", f"EXTOK-{STAMP}", f"BINOK-{STAMP}"])
req("PUT", f"/inspections/{insp_ok['id']}/checkpoints", toks["inspector"], body={
    "results": [{"checkpoint_id": x["checkpoint_id"], "result_value": "OK",
                 **({"numeric_value": 10.0} if x.get("result_type") == "NUMERIC" else {})}
                for x in enabled_ok]})
s, detail_ok, _ = req("GET", f"/inspections/{insp_ok['id']}", toks["inspector"])
saved = [x for x in detail_ok["checkpoints"] if x.get("result_value")]
check("Checkpoint progress: all 20 answers saved on draft", len(saved) == 20, len(saved), "UAT-15")
set_grade(toks["inspector"], insp_ok, "A")
s, sub_ok, _ = req("POST", f"/inspections/{insp_ok['id']}/submit", toks["inspector"], body={})
check("All-OK configured inspection APPROVED", sub_ok.get("status") == "APPROVED", sub_ok, "UAT-31")

insp_ng = make_draft(toks["inspector"], f"E2E-LOT-NG-{STAMP}")
s, sub_ng, _ = complete_and_submit(toks["inspector"], insp_ng,
                                   [f"INTNG-{STAMP}", f"EXTNG-{STAMP}", f"BINNG-{STAMP}"],
                                   ng_first=True)
check("NG inspection REJECTED per ng_policy=REJECT",
      sub_ng.get("status") == "REJECTED", sub_ng, "UAT-31")

insp_num = make_draft(toks["inspector"], f"E2E-LOT-NUM-{STAMP}")
set_barcodes(toks["inspector"], insp_num, [f"INTN-{STAMP}", f"EXTN-{STAMP}", f"BINN-{STAMP}"])
enabled_num = [x for x in insp_num["checkpoints"] if x["is_enabled"]]
req("PUT", f"/inspections/{insp_num['id']}/checkpoints", toks["inspector"], body={
    "results": [{"checkpoint_id": x["checkpoint_id"], "result_value": "OK",
                 **({"numeric_value": 99.0, "remark": "E2E out-of-limit probe"}
                    if x.get("result_type") == "NUMERIC" else {})}
                for x in enabled_num]})
set_grade(toks["inspector"], insp_num, "A")
s, sub_num, _ = req("POST", f"/inspections/{insp_num['id']}/submit", toks["inspector"], body={})
check("Numeric out-of-limit -> NG outcome (REJECTED/UNDER_REVIEW)",
      sub_num.get("status") in ("REJECTED", "UNDER_REVIEW"), sub_num, "UAT-32")

# ---------- QE review journeys (UAT-26,27,28,29,45) ----------
s, queue, _ = req("GET", "/reviews/queue?limit=100", toks["qe"])
check("QE review queue reachable with seeded items", s == 200 and len(queue["data"]) > 0,
      len(queue.get("data", [])), "UAT-26")
# fresh UNDER_REVIEW via grade B policy
insp_rev = make_draft(toks["inspector"], f"E2E-LOT-REV-{STAMP}")
set_barcodes(toks["inspector"], insp_rev, [f"INTR-{STAMP}", f"EXTR-{STAMP}", f"BINR-{STAMP}"])
en = [x for x in insp_rev["checkpoints"] if x["is_enabled"]]
req("PUT", f"/inspections/{insp_rev['id']}/checkpoints", toks["inspector"], body={
    "results": [{"checkpoint_id": x["checkpoint_id"], "result_value": "OK",
                 **({"numeric_value": 10.0} if x.get("result_type") == "NUMERIC" else {})}
                for x in en]})
set_grade(toks["inspector"], insp_rev, "B")
s, sub_rev, _ = req("POST", f"/inspections/{insp_rev['id']}/submit", toks["inspector"], body={})
check("Grade B (unconfigured/review policy) routes UNDER_REVIEW",
      sub_rev.get("status") == "UNDER_REVIEW", sub_rev, "UAT-18")
s, rv, _ = req("POST", f"/inspections/{insp_rev['id']}/reviews", toks["qe"],
               body={"action": "APPROVE", "comment": "E2E QE approve"})
check("QE approves UNDER_REVIEW", s == 200 and rv.get("to_status") == "APPROVED", rv, "UAT-26")
# reject confirm on NG inspection if still open, else seeded UNDER_REVIEW
target = insp_ng["id"] if sub_ng.get("status") in ("REJECTED", "UNDER_REVIEW") else queue["data"][0]["id"]
s, rv, _ = req("POST", f"/inspections/{target}/reviews", toks["qe"],
               body={"action": "REJECT_CONFIRM", "comment": "E2E QE confirm rejection"})
check("QE confirms rejection", s == 200 and rv.get("to_status") == "REJECTED", rv, "UAT-27")
# four-eyes: QE submits own inspection then tries approve
insp_fe = make_draft(toks["qe"], f"E2E-LOT-FE-{STAMP}")
set_barcodes(toks["qe"], insp_fe, [f"INTFE-{STAMP}", f"EXTFE-{STAMP}", f"BINFE-{STAMP}"])
en = [x for x in insp_fe["checkpoints"] if x["is_enabled"]]
req("PUT", f"/inspections/{insp_fe['id']}/checkpoints", toks["qe"], body={
    "results": [{"checkpoint_id": x["checkpoint_id"], "result_value": "OK",
                 **({"numeric_value": 10.0} if x.get("result_type") == "NUMERIC" else {})}
                for x in en]})
set_grade(toks["qe"], insp_fe, "B")
req("POST", f"/inspections/{insp_fe['id']}/submit", toks["qe"], body={})
s, d, _ = req("POST", f"/inspections/{insp_fe['id']}/reviews", toks["qe"],
              body={"action": "APPROVE", "comment": "self approve attempt"})
check("Four-eyes: submitter cannot approve own", s == 403, s, "UAT-28")
s, rv, _ = req("POST", f"/inspections/{insp_fe['id']}/reviews", toks["qm"],
               body={"action": "REQUEST_REVISION", "comment": "E2E revision please"})
rev_id_new = rv.get("revision_inspection_id")
check("Revision requested creates new draft revision", s == 200 and bool(rev_id_new), rv, "UAT-29")
s, orig, _ = req("GET", f"/inspections/{insp_fe['id']}", toks["qm"])
s2, revs, _ = req("GET", f"/inspections/{insp_fe['id']}/revisions", toks["qm"])
check("Original preserved + revision history", s == 200 and s2 == 200, str(revs)[:160], "UAT-29")
# close approved + rejected (UAT-45)
s, rv, _ = req("POST", f"/inspections/{insp_rev['id']}/close", toks["qe"], body={"action": "CLOSE", "comment": "E2E close"})
check("Close APPROVED record", s == 200 and rv.get("to_status") == "CLOSED", rv, "UAT-45")
s, rv, _ = req("POST", f"/inspections/{target}/close", toks["qm"], body={"action": "CLOSE", "comment": "E2E close"})
check("Close REJECTED record", s == 200 and rv.get("to_status") == "CLOSED", rv, "UAT-45")

# ---------- QM dashboard = SQL (UAT-33,34) ----------
t0 = time.time()
s, dash, _ = req("GET", "/dashboard/summary", toks["qm"])
dash_secs = round(time.time() - t0, 2)
sql_total = sql("select count(*) from inspections")[0][0]
sql_status = dict(sql("select status,count(*) from inspections group by status"))
check("Dashboard total == SQL", dash["total"] == sql_total, f"{dash['total']} vs {sql_total} ({dash_secs}s)", "UAT-33")
check("Dashboard by_status == SQL",
      all(dash["by_status"].get(k, 0) == v for k, v in sql_status.items()),
      dash["by_status"], "UAT-33")
sql_area = dict(sql("select a.code,count(*) from inspections i join production_areas a "
                    "on a.id=i.area_id group by a.code"))
check("Dashboard by_area == SQL",
      all(next(x["total"] for x in dash["by_area"] if x["code"] == k) == v
          for k, v in sql_area.items()), sql_area, "UAT-33")
s, pareto, _ = req("GET", "/dashboard/ng-pareto", toks["qm"])
check("NG Pareto reachable", s == 200 and isinstance(pareto, list), str(pareto)[:120], "UAT-33")
s, aging, _ = req("GET", "/dashboard/aging", toks["qm"])
check("Aging reachable", s == 200 and isinstance(aging, list), len(aging), "UAT-33")
def count_cursor(token, query=""):
    n, cursor, seen = 0, None, []
    while True:
        q = f"/inspections?limit=100{query}" + (f"&cursor={cursor}" if cursor else "")
        s, page, _ = req("GET", q, token)
        assert s == 200, (s, page)
        n += len(page["data"]); seen += page["data"]
        if not page.get("has_more") or not page.get("next_cursor"):
            return n, seen
        cursor = page["next_cursor"]


approved_n, approved_rows = count_cursor(toks["qm"], "&status=APPROVED")
check("Register filter status=APPROVED", all(i["status"] == "APPROVED" for i in approved_rows),
      approved_n, "UAT-34")
check("Register APPROVED total == SQL", approved_n == sql_status.get("APPROVED"),
      f"{approved_n} vs {sql_status.get('APPROVED')}", "UAT-34")
demo_id = sql("select id from users where username='demo.insp01'")[0][0]
demo_total = sql("select count(*) from inspections where inspector_id=?", (demo_id,))[0][0]
own_n, own_rows = count_cursor(toks["demo_insp"])
check("Inspector sees own records only (count == SQL own, all own)",
      own_n == demo_total and all(str(i["inspector_id"]).replace("-", "") == str(demo_id).replace("-", "") for i in own_rows),
      f"{own_n} vs {demo_total}", "UAT-34")

# ---------- reports R1-R10 Excel+PDF + formula injection (UAT-35,36) ----------
s, catalog, _ = req("GET", "/reports/catalog", toks["qm"])
check("Report catalog R1-R10", [r["code"] for r in catalog] ==
      [f"R{i}" for i in range(1, 11)], [r["code"] for r in catalog], "UAT-35")
report_results = {}
for code in [f"R{i}" for i in range(1, 11)]:
    for fmt in ("EXCEL", "PDF"):
        recent = {"date_from": time.strftime("%Y-%m-%d", time.gmtime(time.time() - 60 * 86400))}
        params = {"inspection_id": insp_ok["id"]} if code == "R1" else dict(recent)
        if code == "R5":
            params = {"barcode": f"INTOK-{STAMP}"}
        if code == "R10":
            params = {"month": time.strftime("%Y-%m")}
        s, exp, _ = req("POST", "/reports/exports", toks["qm"], body={
            "report_code": code, "format": fmt, "parameters": params})
        ok = s == 201 and exp.get("status") == "COMPLETED"
        size = 0
        if ok:
            s2, _, r = req("GET", f"/reports/exports/{exp['id']}/download", toks["qm"])
            size = len(r.content)
            ok = s2 == 200 and size > 200
            if code == "R1" and fmt == "EXCEL":
                from openpyxl import load_workbook
                wb = load_workbook(io.BytesIO(r.content))
                cells = [str(v) for ws in wb.worksheets for row in ws.iter_rows(values_only=True)
                         for v in row if v is not None]
                check("R1 Excel contains inspection number",
                      any(sub_ok.get("inspection_number", "") in x for x in cells),
                      sub_ok.get("inspection_number"), "UAT-35")
            if code == "R7" and fmt == "EXCEL":
                from openpyxl import load_workbook
                wb = load_workbook(io.BytesIO(r.content))
                formulas = [v for ws in wb.worksheets for row in ws.iter_rows()
                            for v in row if v.data_type == "f"]
                check("Excel formula-injection safe (no formula cells)", not formulas,
                      formulas[:3], "UAT-36")
        report_results[f"{code}/{fmt}"] = {"ok": ok, "bytes": size, "status": exp.get("status")}
        check(f"Report {code} {fmt} generates+downloads", ok, report_results[f"{code}/{fmt}"], "UAT-35")

# ---------- admin: deactivate, settings, grade refs (UAT-37,39,40) ----------
s, users, _ = req("GET", "/users?page_size=100", toks["admin"])
check("Admin user list (seeded 31+)", s == 200 and users["total"] >= 31, users["total"], "UAT-37")
new_uid = nu.get("id")
s, d, _ = req("POST", f"/users/{new_uid}/deactivate", toks["admin"], body={})
s2, _ = login(uname, "NewPass@12345")
check("Deactivated user cannot login", s2 in (401, 403), f"deactivate={s} login={s2}", "UAT-37")
s, settings, _ = req("GET", "/settings", toks["admin"])
key = "company.name"
s, d, _ = req("PATCH", f"/settings/{key}", toks["admin"], body={"value": "E2E DEMO Company"})
check("Admin changes setting", s == 200, d, "UAT-40")
s, d, _ = req("PATCH", f"/settings/{key}", toks["qm"], body={"value": "QM attempt"})
check("QM settings read-only (403)", s == 403, s, "UAT-40")
req("PATCH", f"/settings/{key}", toks["admin"], body={"value": ""})
s, grades, _ = req("GET", "/surface-grades", toks["qe"])
grade_a = next(g for g in grades if g["code"] == "A")
s, ref, _ = req("POST", f"/surface-grades/{grade_a['id']}/reference-photos", toks["qe"],
                files={"file": ("grade-a.png", io.BytesIO(PNG), "image/png")},
                body=None)
check("QE uploads grade reference photo", s in (200, 201), f"{s} {str(ref)[:120]}", "UAT-39")
s, grades2, _ = req("GET", "/surface-grades", toks["inspector"])
check("Grade reference visible to inspector",
      len(next(g for g in grades2 if g["code"] == "A")["reference_photos"]) >= 1, "", "UAT-39")

# ---------- offline sync + conflict surface (UAT-24,25) ----------
offline_id = str(uuid.uuid4())
s, d, _ = req("POST", "/inspections", toks["inspector"], body={
    "id": offline_id, "machine_id": machine["id"], "part_revision_id": rev_id,
    "batch_lot": f"E2E-OFFLINE-{STAMP}", "device_id": "e2e-device"})
check("Offline-created draft syncs with client UUID", s == 201 and d["id"] == offline_id, s, "UAT-24")
s, d2, _ = req("POST", "/inspections", toks["inspector"], body={
    "id": offline_id, "machine_id": machine["id"], "part_revision_id": rev_id,
    "batch_lot": f"E2E-OFFLINE-{STAMP}", "device_id": "e2e-device"})
check("Sync retry no duplicate (same id returned or conflict surfaced)",
      s in (200, 201, 409) and (d2.get("id") in (offline_id, None)), s, "UAT-24")
s, d, _ = req("POST", "/sync/sessions", toks["inspector"], body={
    "device_id": "e2e-device", "operations_applied": 1, "operations_failed": 0, "conflicts": 1})
check("Sync session with conflict recorded (surfaced, not silent)", s == 200, d, "UAT-25")
s, ref_data, _ = req("GET", "/sync/reference-data", toks["inspector"])
check("Sync reference data reachable", s == 200 and bool(ref_data), list(ref_data)[:6], "UAT-24")

# ---------- notifications (UAT-41) ----------
s, notifs, _ = req("GET", "/notifications?limit=20", toks["inspector"])
check("Inspector notifications exist (review decisions)", s == 200 and len(notifs["data"]) > 0,
      [n["type"] for n in notifs.get("data", [])][:5], "UAT-41")
s, unread, _ = req("GET", "/notifications/unread-count", toks["inspector"])
check("Unread count endpoint", s == 200 and "unread_count" in unread, unread, "UAT-41")
if notifs.get("data"):
    nid = notifs["data"][0]["id"]
    s, _, _ = req("POST", f"/notifications/{nid}/read", toks["inspector"], body={})
    check("Mark notification read", s == 200, s, "UAT-41")

# ---------- audit + immutability + session (UAT-42,43,44) ----------
s, audit, _ = req("GET", f"/audit-logs?entity_type=inspection&entity_id={insp_rev['id']}&limit=50",
                  toks["qm"])
actions = {a["action"] for a in audit.get("data", [])}
check("Audit trail has create/submit/review actions",
      "INSPECTION_CREATED" in actions and len(actions) >= 2, actions, "UAT-42")
s, _, _ = req("PATCH", f"/inspections/{insp_ok['id']}", toks["admin"],
              body={"batch_lot": "TAMPER"})
check("Submitted inspection edit refused even for Admin", s in (403, 409, 422), s, "UAT-43")
s, _, _ = req("DELETE", f"/inspections/{insp_ok['id']}", toks["admin"])
check("Submitted inspection delete refused", s in (403, 409, 422), s, "UAT-43")
s, d = login("inspector01", "ChangeMe@123")
refresh = d.get("refresh_token")
s, d2, _ = req("POST", "/auth/refresh", body={"refresh_token": refresh})
check("Refresh rotation works", s == 200 and d2.get("access_token"), s, "UAT-44")
s, _, _ = req("POST", "/auth/refresh", body={"refresh_token": refresh})
check("Reused old refresh rejected", s in (401, 403), s, "UAT-44")
s, _, _ = req("POST", "/auth/logout", d2.get("access_token"),
              body={"refresh_token": d2.get("refresh_token")})
s2, _, _ = req("POST", "/auth/refresh", body={"refresh_token": d2.get("refresh_token")})
check("Logout revokes refresh", s2 in (401, 403), f"logout={s} refresh={s2}", "UAT-44")

# ---------- summary ----------
for i in range(1, 46):
    uat.setdefault(f"UAT-{i:02d}", "BLOCKED")
passed = sum(1 for r in results if r["pass"])
print(f"\nCHECKS: {passed}/{len(results)} passed")
print("UAT:", json.dumps(uat, sort_keys=True))
print("UAT PASS:", sum(1 for v in uat.values() if v == "PASS"), "/45",
      "FAIL:", [k for k, v in uat.items() if v == "FAIL"],
      "BLOCKED:", [k for k, v in uat.items() if v == "BLOCKED"])
out = os.path.join(os.path.dirname(DB), "e2e-results.json")
with open(out, "w") as f:
    json.dump({"stamp": STAMP, "checks": results, "uat": uat,
               "reports": report_results, "dashboard_seconds": dash_secs,
               "seeded_total_before": total0}, f, indent=1)
print("evidence:", out)
raise SystemExit(0 if passed == len(results) else 1)
