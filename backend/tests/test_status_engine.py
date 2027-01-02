"""Pure status-engine tests (LLD §7.3): unconfigured rules NEVER auto-approve."""
from app.models import DEFAULT_RULE_SET
from app.services import calculate_status, evaluate_checkpoint

BARCODES = [{"barcode_type": t, "normalized_value": f"BC-{t}", "validation_status": "VALID"}
            for t in ("INTERNAL", "EXTERNAL", "BIN_CARD")]


def cp(code, label="Checkpoint CP-01 [QE TO CONFIGURE]", enabled=True, required=True,
       result="OK", ng_values=None, result_type="PASS_FAIL", numeric=None,
       numeric_min=None, numeric_max=None):
    return {"code": code, "result_value": result, "numeric_value": numeric,
            "snapshot": {"label": label, "is_enabled": enabled, "is_required": required,
                         "result_type": result_type, "ng_values": ng_values or ["NG"],
                         "numeric_min": numeric_min, "numeric_max": numeric_max,
                         "config": {}}}


def configured_rules(**overrides):
    rules = {"ng_policy": "REJECT",
             "grade_policy": {"A": "PASS", "B": "REVIEW", "C": "REJECT"},
             "barcode_policy": {"invalid_format": "BLOCK", "duplicate": "WARN"},
             "required_photo_policy": "BLOCK", "rules_configured": True}
    rules.update(overrides)
    return rules


def test_unconfigured_rules_route_to_review_never_approve():
    result = calculate_status([cp("CP-01")], BARCODES, "A", dict(DEFAULT_RULE_SET))
    assert result["status"] == "UNDER_REVIEW"
    assert any(r["code"] == "RULES_NOT_CONFIGURED" for r in result["reasons"])


def test_configured_all_pass_approves():
    result = calculate_status(
        [cp("CP-01", label="Surface finish")], BARCODES, "A", configured_rules())
    assert result["status"] == "APPROVED"


def test_ng_with_reject_policy_rejects():
    result = calculate_status(
        [cp("CP-01", label="Surface finish", result="NG")], BARCODES, "A", configured_rules())
    assert result["status"] == "REJECTED"
    assert result["verdicts"]["CP-01"] == "NG"


def test_ng_with_review_policy_reviews():
    # Optional checkpoint NG follows the configured REVIEW policy.
    result = calculate_status(
        [cp("CP-01", label="Surface finish", result="NG", required=False)],
        BARCODES, "A", configured_rules(ng_policy="REVIEW"))
    assert result["status"] == "UNDER_REVIEW"


def test_mandatory_ng_always_rejects_regardless_of_policy():
    for rules in (configured_rules(ng_policy="REVIEW"), dict(DEFAULT_RULE_SET)):
        result = calculate_status(
            [cp("CP-01", label="Surface finish", result="NG")],
            BARCODES, "A", rules)
        assert result["status"] == "REJECTED"
        assert any(r["code"] == "NG_CHECKPOINT" and r["mandatory"]
                   for r in result["reasons"])


def test_grade_b_review_grade_c_reject():
    cps = [cp("CP-01", label="Surface finish")]
    assert calculate_status(cps, BARCODES, "B", configured_rules())["status"] == "UNDER_REVIEW"
    assert calculate_status(cps, BARCODES, "C", configured_rules())["status"] == "REJECTED"


def test_missing_items_block_submit():
    result = calculate_status([cp("CP-01", result=None)], BARCODES[:2], None,
                              configured_rules())
    assert result["status"] is None
    assert "checkpoint:CP-01" in result["missing"]
    assert "barcode:BIN_CARD" in result["missing"]
    assert "surface_grade" in result["missing"]


def test_disabled_optional_checkpoints_excluded():
    result = calculate_status(
        [cp("CP-01", label="Surface finish"),
         cp("CP-02", enabled=False, required=False, result=None)],
        BARCODES, "A", configured_rules())
    assert result["status"] == "APPROVED"
    assert "CP-02" not in result["verdicts"]


def test_required_unset_blocks_even_if_disabled():
    result = calculate_status(
        [cp("CP-01", label="Surface finish"),
         cp("CP-02", enabled=False, required=True, result=None)],
        BARCODES, "A", configured_rules())
    assert result["status"] is None
    assert "checkpoint:CP-02" in result["missing"]


def test_numeric_limits():
    snap = {"result_type": "NUMERIC", "numeric_min": 9.5, "numeric_max": 10.5,
            "ng_values": [], "config": {}}
    assert evaluate_checkpoint(snap, None, 10.0) == "PASS"
    assert evaluate_checkpoint(snap, None, 11.0) == "NG"
    assert evaluate_checkpoint(snap, None, 9.0) == "NG"
    assert evaluate_checkpoint(snap, None, None) == "UNSET"


def test_duplicate_barcode_warn_vs_review():
    dup = [dict(b, validation_status="DUPLICATE_WARNING") if i == 0 else b
           for i, b in enumerate(BARCODES)]
    cps = [cp("CP-01", label="Surface finish")]
    # PDF-flow fix: duplicate barcode never auto-approves, even under
    # the old WARN default — floor is UNDER_REVIEW (QE disposition).
    assert calculate_status(cps, dup, "A", configured_rules())["status"] == "UNDER_REVIEW"
    rules = configured_rules(barcode_policy={"invalid_format": "BLOCK", "duplicate": "REVIEW"})
    assert calculate_status(cps, dup, "A", rules)["status"] == "UNDER_REVIEW"


def test_invalid_barcode_blocks():
    bad = [dict(b, validation_status="INVALID_FORMAT") if i == 0 else b
           for i, b in enumerate(BARCODES)]
    result = calculate_status([cp("CP-01", label="Surface finish")], bad, "A",
                              configured_rules())
    assert result["status"] is None
    assert "barcode_invalid:INTERNAL" in result["missing"]
