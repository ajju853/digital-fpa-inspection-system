"""Slice 3 (QM role E2E) regressions found on the UAT sandbox copy.

- Blank checkpoint / grade labels were accepted via the API although
  the web UI requires a label.
- An enabled SELECT checkpoint with no select_options PASSed any
  value in the status engine, silently disabling NG detection.
- Report exports accepted unknown parameter keys (typos silently
  ignored, filter believed applied).
- A zero-length shift (start == end) silently became a 24-hour
  handover period.
"""
import uuid
from datetime import timedelta

from app.gauge_service import today_ist

from tests.conftest import auth


def _draft(client, tokens):
    templates = client.get("/api/v1/inspection-templates",
                           headers=auth(tokens, "qm01")).json()
    glob = next(t for t in templates if t["code"] == "GLOBAL-FPA")
    r = client.post(f"/api/v1/inspection-templates/{glob['id']}/versions",
                    headers=auth(tokens, "qm01"), json={})
    assert r.status_code == 201, r.text
    return r.json()


def _payload(version):
    return [{
        "checkpoint_id": c["checkpoint_id"], "label": c["label"],
        "instruction": c["instruction"],
        "acceptance_criteria": c["acceptance_criteria"],
        "result_type": c["result_type"], "is_required": c["is_required"],
        "is_enabled": c["is_enabled"], "sort_order": i + 1,
        "numeric_min": c["numeric_min"], "numeric_max": c["numeric_max"],
        "unit": c["unit"], "select_options": c["select_options"],
        "ng_values": c["ng_values"], "photo_required": c["photo_required"],
        "config": c["config"] or {},
    } for i, c in enumerate(
        sorted(version["checkpoints"], key=lambda x: x["sort_order"]))]


def test_blank_checkpoint_label_rejected(client, tokens):
    draft = _draft(client, tokens)
    payload = _payload(draft)
    payload[0]["label"] = "   "
    r = client.put(f"/api/v1/template-versions/{draft['id']}/checkpoints",
                   headers=auth(tokens, "qm01"),
                   json={"checkpoints": payload})
    assert r.status_code == 422, r.text


def test_enabled_select_without_options_rejected(client, tokens):
    draft = _draft(client, tokens)
    payload = _payload(draft)
    payload[0].update(label="QM select check", result_type="SELECT",
                      is_enabled=True, select_options=None, ng_values=None)
    r = client.put(f"/api/v1/template-versions/{draft['id']}/checkpoints",
                   headers=auth(tokens, "qm01"),
                   json={"checkpoints": payload})
    assert r.status_code == 422, r.text
    # ng_values outside the option list are equally meaningless.
    payload[0].update(select_options=["Good", "Bad"], ng_values=["Ugly"])
    r = client.put(f"/api/v1/template-versions/{draft['id']}/checkpoints",
                   headers=auth(tokens, "qm01"),
                   json={"checkpoints": payload})
    assert r.status_code == 422, r.text
    # A properly configured SELECT checkpoint saves fine.
    payload[0].update(ng_values=["Bad"])
    r = client.put(f"/api/v1/template-versions/{draft['id']}/checkpoints",
                   headers=auth(tokens, "qm01"),
                   json={"checkpoints": payload})
    assert r.status_code == 200, r.text


def test_blank_grade_label_rejected_and_label_trimmed(client, tokens):
    grades = client.get("/api/v1/surface-grades",
                        headers=auth(tokens, "qm01")).json()
    grade = grades[0]
    r = client.patch(f"/api/v1/surface-grades/{grade['id']}",
                     headers=auth(tokens, "qm01"), json={"label": "  "})
    assert r.status_code == 422, r.text
    r = client.patch(f"/api/v1/surface-grades/{grade['id']}",
                     headers=auth(tokens, "qm01"),
                     json={"label": f"  {grade['label']}  "})
    assert r.status_code == 200, r.text
    assert r.json()["label"] == grade["label"]


def test_report_unknown_parameter_rejected(client, tokens):
    # Relative date: a fixed 2026-01-01 eventually exceeds the
    # 366-day report range limit and 422s for the wrong reason.
    date_from = (today_ist() - timedelta(days=30)).isoformat()
    r = client.post("/api/v1/reports/exports", headers=auth(tokens, "qm01"),
                    json={"report_code": "R7", "format": "EXCEL",
                          "parameters": {"date_fromm": date_from}})
    assert r.status_code == 422, r.text
    r = client.post("/api/v1/reports/exports", headers=auth(tokens, "qm01"),
                    json={"report_code": "R7", "format": "EXCEL",
                          "parameters": {"date_from": date_from}})
    assert r.status_code == 201, r.text


def test_zero_length_shift_rejected_create_and_patch(client, tokens):
    areas = client.get("/api/v1/production-areas",
                       headers=auth(tokens, "qm01")).json()
    name = f"QM-{uuid.uuid4().hex[:6]}"
    r = client.post("/api/v1/intelligence/shifts",
                    headers=auth(tokens, "qm01"),
                    json={"area_id": areas[0]["id"], "name": name,
                          "start_time": "01:00", "end_time": "01:00"})
    assert r.status_code == 422, r.text
    r = client.post("/api/v1/intelligence/shifts",
                    headers=auth(tokens, "qm01"),
                    json={"area_id": areas[0]["id"], "name": name,
                          "start_time": "22:00", "end_time": "06:00"})
    assert r.status_code == 201, r.text
    shift_id = r.json()["id"]
    r = client.patch(f"/api/v1/intelligence/shifts/{shift_id}",
                     headers=auth(tokens, "qm01"),
                     json={"end_time": "22:00"})
    assert r.status_code == 422, r.text
