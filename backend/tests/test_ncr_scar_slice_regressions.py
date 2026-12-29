"""NCR/8D/CAPA/SCAR slice regressions (10-agent API audit).

- SCAR read scope applies on shared NCR routes (Inspector
  ncr:read must not bypass the /sqm/scars 403).
- Supplier-response received_at cannot predate SCAR issue.
- New CORRECTION during QUICK_CAPA clean-lot monitoring
  invalidates the window (lots don't count while unverified).
- Lot received before the effectiveness window, decided NG
  during monitoring, is not a recurrence (no re-open).
- NCR source labels cannot be forged; linked quarantine part
  must match.
- D3 containment cleared after D4 still blocks D8/close;
  stage field edits are audit-logged before/after.
Synthetic data in the isolated test DB only.
"""
import uuid

import pytest

from tests.conftest import auth, login
from tests.test_containment_quarantine_phase2 import fresh
from tests.test_containment_quarantine_phase2 import \
    create as create_hold
from tests.test_ncr_8d_capa_phase3 import (add_action, complete,
                                           create_ncr, stage, uid,
                                           verify, whys)
from tests.test_ncr_scar_group_c import pending_lot, scar_detail
from tests.test_sqm_phase3_scorecard_scar import (decide_lot,
                                                  issue_scar,
                                                  setup_supplier)


@pytest.fixture(scope="module")
def store(client, tokens):
    return login(client, "store01")


def _scar(client, tokens, store, tag):
    supplier, part = setup_supplier(client, tokens, tag)
    _b, bad = decide_lot(client, tokens, store, supplier, part,
                         f"{tag}-BAD", ok=False)
    r = issue_scar(client, tokens, bad)
    assert r.status_code == 201, r.text
    return supplier, part, r.json()


def _monitoring_scar(client, tokens, store, tag):
    supplier, part, scar = _scar(client, tokens, store, tag)
    r = client.post(
        f"/api/v1/sqm/scars/{scar['id']}/supplier-response",
        headers=auth(tokens, "qe01"),
        json={"supplier_response_summary": "Die replaced."})
    assert r.status_code == 200, r.text
    corr = add_action(client, tokens, "qe01", scar["id"],
                      "CORRECTION", uid(tokens, "qe01"))
    assert complete(client, tokens, "qe01",
                    corr["id"]).status_code == 200
    assert verify(client, tokens, "qm01",
                  corr["id"]).status_code == 200
    detail = scar_detail(client, tokens, scar["id"])
    assert detail["effectiveness_status"] == "MONITORING"
    return supplier, part, scar


def test_scar_read_scope_on_ncr_routes(client, tokens, store):
    _s, _p, scar = _scar(client, tokens, store, "SLLEAK")
    client.post(f"/api/v1/sqm/scars/{scar['id']}/supplier-response",
                headers=auth(tokens, "qe01"),
                json={"supplier_response_summary": "supplier reply"})
    # Inspector: 403 on SCAR routes AND shared NCR routes.
    for url in (f"/api/v1/sqm/scars/{scar['id']}",
                f"/api/v1/ncr/{scar['id']}"):
        r = client.get(url, headers=auth(tokens, "inspector01"))
        assert r.status_code == 403, (url, r.text)
    r = client.get("/api/v1/ncr", headers=auth(tokens, "inspector01"))
    assert r.status_code == 200
    assert scar["id"] not in [x["id"] for x in r.json()["data"]]
    assert r.json()["summary"]["open_ncrs"] == 0
    # QE/QM/Admin (sqm:reports / scar_manage) still read it.
    for who in ("qe01", "qm01", "admin"):
        r = client.get(f"/api/v1/ncr/{scar['id']}",
                       headers=auth(tokens, who))
        assert r.status_code == 200, (who, r.text)
    # Inspector's own assigned SCAR action stays workable:
    # visible in my-actions and completable, evidence denied.
    action = add_action(client, tokens, "qe01", scar["id"],
                        "CORRECTIVE", uid(tokens, "inspector01"))
    r = client.get("/api/v1/ncr/my-actions",
                   headers=auth(tokens, "inspector01"))
    assert action["id"] in [a["id"] for a in r.json()["data"]]
    assert complete(client, tokens, "inspector01",
                    action["id"]).status_code == 200
    r = client.get(f"/api/v1/ncr/actions/{action['id']}/evidence",
                   headers=auth(tokens, "inspector01"))
    assert r.status_code == 403, r.text
    r = client.get(f"/api/v1/ncr/actions/{action['id']}/evidence",
                   headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text


def test_supplier_response_cannot_predate_scar(client, tokens, store):
    _s, _p, scar = _scar(client, tokens, store, "SLBACK")
    r = client.post(
        f"/api/v1/sqm/scars/{scar['id']}/supplier-response",
        headers=auth(tokens, "qe01"),
        json={"supplier_response_summary": "backdated",
              "received_at": "2020-01-01"})
    assert r.status_code == 422, r.text
    detail = scar_detail(client, tokens, scar["id"])
    assert detail["supplier_response_summary"] is None
    assert detail["supplier_response_received_at"] is None


def test_new_correction_invalidates_scar_monitoring(
        client, tokens, store):
    supplier, part, scar = _monitoring_scar(
        client, tokens, store, "SLMON")
    corr2 = add_action(client, tokens, "qe01", scar["id"],
                       "CORRECTION", uid(tokens, "qe01"),
                       "Second correction")
    detail = scar_detail(client, tokens, scar["id"])
    assert detail["effectiveness_status"] == "NOT_CHECKED"
    assert detail["effectiveness_started_at"] is None
    assert detail["effectiveness_clean_lots_count"] == 0
    # Clean lot does not count until re-verified + restarted.
    decide_lot(client, tokens, store, supplier, part,
               "SLMON-CLEAN0", ok=True)
    detail = scar_detail(client, tokens, scar["id"])
    assert detail["effectiveness_clean_lots_count"] == 0
    assert complete(client, tokens, "qe01",
                    corr2["id"]).status_code == 200
    assert verify(client, tokens, "qm01",
                  corr2["id"]).status_code == 200
    detail = scar_detail(client, tokens, scar["id"])
    assert detail["effectiveness_status"] == "MONITORING"
    decide_lot(client, tokens, store, supplier, part,
               "SLMON-CLEAN1", ok=True)
    detail = scar_detail(client, tokens, scar["id"])
    assert detail["effectiveness_clean_lots_count"] == 1


def test_pre_window_ng_lot_does_not_reopen_scar(
        client, tokens, store):
    supplier, part, scar = _scar(client, tokens, store, "SLREOPEN")
    # NG lot received BEFORE monitoring starts.
    _pb, pending = pending_lot(client, tokens, store, supplier,
                               part, "SLREOPEN-PRE")
    r = client.put(f"/api/v1/sqm/iqc/{pending['id']}/results",
                   headers=auth(tokens, "inspector01"), json={
                       "results": [{"check_label": "Width",
                                    "is_mandatory": True,
                                    "verdict": "NG"}],
                       "sample_qty": 10, "inspected_qty": 10,
                       "rejected_qty": 2})
    assert r.status_code == 200, r.text
    client.post(f"/api/v1/sqm/scars/{scar['id']}/supplier-response",
                headers=auth(tokens, "qe01"),
                json={"supplier_response_summary": "Die replaced."})
    corr = add_action(client, tokens, "qe01", scar["id"],
                      "CORRECTION", uid(tokens, "qe01"))
    assert complete(client, tokens, "qe01",
                    corr["id"]).status_code == 200
    assert verify(client, tokens, "qm01",
                  corr["id"]).status_code == 200
    assert scar_detail(client, tokens,
                       scar["id"])["effectiveness_status"] == \
        "MONITORING"
    r = client.post(f"/api/v1/sqm/iqc/{pending['id']}/submit",
                    headers=auth(tokens, "inspector01"), json={})
    assert r.status_code == 200 and r.json()["verdict"] == "REJECTED"
    detail = scar_detail(client, tokens, scar["id"])
    assert detail["scar_discipline"] == "QUICK_CAPA"
    assert detail["effectiveness_status"] == "MONITORING"
    assert detail["reopened_count"] == 0
    assert detail["supplier_response_summary"] == "Die replaced."
    # A lot received AFTER the window opened still re-opens.
    decide_lot(client, tokens, store, supplier, part,
               "SLREOPEN-REPEAT", ok=False)
    detail = scar_detail(client, tokens, scar["id"])
    assert detail["scar_discipline"] == "FULL_8D"
    assert detail["effectiveness_status"] == "FAIL"
    assert detail["reopened_count"] == 1


def test_ncr_source_label_and_link_integrity(client, tokens):
    machine_id, part_id, rev_id, _ = fresh("SLSRC")
    for source in ("IQC_REJECT", "FPA_NG", "REPEAT_ALERT"):
        r, _ = create_ncr(client, tokens, "qe01", machine_id,
                          part_id, rev_id, severity="MINOR",
                          source_type=source)
        assert r.status_code == 422, (source, r.text)
    # Quarantine hold for another part cannot be borrowed.
    m2, p2, rev2, _ = fresh("SLSRC2")
    hold, _ = create_hold(client, tokens, "inspector01",
                          m2, p2, rev2)
    assert hold.status_code == 201, hold.text
    r, _ = create_ncr(client, tokens, "qe01", machine_id, part_id,
                      rev_id, severity="MINOR",
                      quarantine_id=hold.json()["id"])
    assert r.status_code == 422, r.text


def test_containment_clear_blocks_d8_and_stage_audit(
        client, tokens):
    machine_id, part_id, rev_id, _ = fresh("SLCONT")
    r, _ = create_ncr(client, tokens, "qe01", machine_id, part_id,
                      rev_id, severity="MAJOR",
                      containment_summary="lot held")
    nid = r.json()["id"]
    for target in ("D2", "D3", "D4"):
        assert stage(client, tokens, "qe01", nid,
                     target).status_code == 200
    assert whys(client, tokens, "qe01", nid, 3).status_code == 200
    assert stage(client, tokens, "qe01", nid, "D5").status_code == 200
    action = add_action(client, tokens, "qe01", nid, "CORRECTIVE",
                        uid(tokens, "inspector01"))
    assert stage(client, tokens, "qe01", nid, "D6").status_code == 200
    assert complete(client, tokens, "inspector01",
                    action["id"]).status_code == 200
    assert verify(client, tokens, "qe01",
                  action["id"]).status_code == 200
    r = client.post(f"/api/v1/ncr/{nid}/effectiveness",
                    headers=auth(tokens, "qm01"),
                    json={"result": "PASS", "note": "effective"})
    assert r.status_code == 200, r.text
    assert stage(client, tokens, "qe01", nid, "D7",
                 preventive_summary="CP updated").status_code == 200
    # Clearing D3 containment now blocks D8 (and close).
    r = stage(client, tokens, "qe01", nid, "D7",
              containment_summary="")
    assert r.status_code == 200, r.text
    assert any("containment" in b.lower()
               for b in r.json()["close_blockers"])
    r = stage(client, tokens, "qe01", nid, "D8")
    assert r.status_code == 409, r.text
    # Field edit is in the audit trail with before/after.
    from app import models
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        rows = (db.query(models.AuditLog)
                .filter(models.AuditLog.entity_id
                        == uuid.UUID(nid),
                        models.AuditLog.action
                        == "NCR_STAGE_ADVANCED").all())
        edits = [row for row in rows
                 if row.before and "containment_summary" in row.before]
        assert edits and edits[-1].before["containment_summary"] \
            == "lot held"
        assert edits[-1].after["containment_summary"] is None
    finally:
        db.close()
    # Restoring containment unblocks D8 + QM close.
    assert stage(client, tokens, "qe01", nid, "D7",
                 containment_summary="lot held in Red Cage"
                 ).status_code == 200
    assert stage(client, tokens, "qe01", nid, "D8").status_code == 200
    r = client.post(f"/api/v1/ncr/{nid}/close",
                    headers=auth(tokens, "qm01"), json={})
    assert r.status_code == 200, r.text
