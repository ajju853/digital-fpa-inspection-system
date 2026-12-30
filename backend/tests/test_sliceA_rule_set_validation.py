"""Slice A live-E2E regressions (main 4a9a579):

1. rule_set policy *values* were stored verbatim and silently ignored
   by services.calculate_status (grade_policy {"A": "APPROVE"} never
   auto-approved; ng_policy "IGNORE" / duplicate "BLOCK" from older
   docs never applied) — QM believed a policy was in force that never
   took effect. Unknown keys were already rejected; values now are too.
2. A SELECT checkpoint snapshot with no select_options (legacy/imported
   row; publish blocks it today) evaluated any answer as PASS.
"""
import uuid

from tests.conftest import auth


def _draft_version(client, tokens):
    qm = auth(tokens, "qm01")
    r = client.post("/api/v1/inspection-templates", headers=qm, json={
        "code": f"SLA-T-{uuid.uuid4().hex[:8].upper()}",
        "name": "Slice A Template"})
    assert r.status_code == 201, r.text
    r = client.post(
        f"/api/v1/inspection-templates/{r.json()['id']}/versions",
        headers=qm, json={})
    assert r.status_code == 201, r.text
    return r.json()


def test_rule_set_bogus_policy_values_rejected(client, tokens):
    qm = auth(tokens, "qm01")
    tv = _draft_version(client, tokens)
    bogus_sets = [
        {"ng_policy": "APPROVE"},
        {"ng_policy": "IGNORE"},
        {"grade_policy": {"A": "APPROVE"}},
        {"grade_policy": {"B": "MAYBE"}},
        {"grade_policy": "PASS"},
        {"barcode_policy": {"invalid_format": "IGNORE"}},
        {"barcode_policy": {"duplicate": "BLOCK"}},
        {"barcode_policy": {"duplicate": "ALLOW"}},
        {"barcode_policy": {"bogus_key": "WARN"}},
        {"barcode_policy": "WARN"},
        {"required_photo_policy": "SKIP"},
        {"auto_close_approved": "yes"},
        {"rules_configured": "true"},
    ]
    for bogus in bogus_sets:
        r = client.patch(f"/api/v1/template-versions/{tv['id']}",
                         headers=qm, json={"rule_set": bogus})
        assert r.status_code == 422, (bogus, r.text)
    # Stored rule_set untouched by every rejected patch.
    got = client.get(f"/api/v1/template-versions/{tv['id']}",
                     headers=qm).json()
    assert got["rule_set"] == tv["rule_set"]


def test_rule_set_valid_policy_values_accepted(client, tokens):
    qm = auth(tokens, "qm01")
    tv = _draft_version(client, tokens)
    known = {"ng_policy": "REJECT",
             "grade_policy": {"A": "PASS", "B": "REVIEW", "C": "REJECT"},
             "barcode_policy": {"invalid_format": "REVIEW",
                                "duplicate": "REJECT"},
             "required_photo_policy": "REVIEW",
             "auto_close_approved": True, "rules_configured": True}
    r = client.patch(f"/api/v1/template-versions/{tv['id']}",
                     headers=qm, json={"rule_set": known})
    assert r.status_code == 200, r.text
    assert r.json()["rule_set"] == known


def test_select_checkpoint_without_options_never_passes():
    from app.services import evaluate_checkpoint
    snapshot = {"result_type": "SELECT", "select_options": [],
                "ng_values": []}
    assert evaluate_checkpoint(snapshot, "ANYTHING", None) == "UNSET"
    snapshot = {"result_type": "SELECT", "ng_values": []}
    assert evaluate_checkpoint(snapshot, "OK", None) == "UNSET"
    # Configured SELECT still evaluates normally.
    snapshot = {"result_type": "SELECT",
                "select_options": ["MATCH", "MISMATCH"],
                "ng_values": ["MISMATCH"]}
    assert evaluate_checkpoint(snapshot, "MATCH", None) == "PASS"
    assert evaluate_checkpoint(snapshot, "MISMATCH", None) == "NG"
    assert evaluate_checkpoint(snapshot, "GARBAGE", None) == "UNSET"
