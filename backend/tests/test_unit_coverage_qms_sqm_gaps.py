"""Targeted unit tests for previously untested pure critical logic.

Coverage-gap slice (2026-12-29): QMS/SQM helpers that were only ever
exercised indirectly through API flows -- IQC verdict matrix, scorecard
period/status/disclaimer maths, patrol shift maths, containment qty /
photo-key guards, NCR 5-Why/effectiveness rules, changeover status
derivation and release-gate policy helpers. Pure functions only:
SimpleNamespace fakes, no DB, no client fixture.
"""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace as NS

import pytest

from app import changeover_service as co
from app import containment_service as ct
from app import ncr_service as ncr
from app import patrol_service as patrol
from app import release_gate as rg
from app import sqm_models as sm
from app import sqm_service as sqm
from app.deps import ApiError

UTC = timezone.utc


def assert_422(fn, *args, **kwargs):
    with pytest.raises(ApiError) as exc:
        fn(*args, **kwargs)
    assert exc.value.status_code == 422
    return exc.value


# ---------------------------------------------------------------- SQM input gates
class TestSqmInputGates:
    def test_clean_trims_and_blank_is_none(self):
        assert sqm._clean("  Acme  ", "name") == "Acme"
        assert sqm._clean("   ", "name") is None
        assert sqm._clean(None, "name") is None
        assert sqm._clean(42, "name") == "42"

    @pytest.mark.parametrize("value", [None, "", "   "])
    def test_clean_required_rejects_blank(self, value):
        err = assert_422(sqm._clean, value, "name", required=True)
        assert err.details["fields"] == {"name": ["required"]}

    def test_clean_max_length(self):
        assert sqm._clean("abc", "name", max_length=3) == "abc"
        assert_422(sqm._clean, "abcd", "name", max_length=3)

    def test_enum_normalises_case_and_default(self):
        assert sqm._enum(" approved ", ("APPROVED", "HOLD"), "s") == "APPROVED"
        assert sqm._enum(None, ("APPROVED",), "s", default="HOLD") == "HOLD"
        assert sqm._enum(None, ("APPROVED",), "s") is None
        assert_422(sqm._enum, "MAYBE", ("APPROVED",), "s")

    @pytest.mark.parametrize("value,expected", [
        (0, "0"), (5, "5"), ("12.345", "12.345"), (Decimal("1.5"), "1.5"),
        (" 7 ", "7"), ("1e2", "100"),
    ])
    def test_dec_accepts_numeric_14_3(self, value, expected):
        assert sqm._dec(value, "qty") == Decimal(expected)

    @pytest.mark.parametrize("value", [
        None, True, False, "abc", "", "NaN", "Infinity", "-Infinity",
        "1.0001", -1, "-0.001", "999999999999",  # 12 integer digits > Numeric(14,3)
    ])
    def test_dec_rejects_bool_nonfinite_4dp_negative_overflow(self, value):
        assert_422(sqm._dec, value, "qty")

    def test_dec_upper_bound_exact(self):
        assert sqm._dec("99999999999.999", "qty") == Decimal("99999999999.999")
        assert_422(sqm._dec, "99999999999.9999", "qty")

    def test_spec_dec_allows_negative_4dp_only(self):
        assert sqm._spec_dec("-0.05", "spec_min") == Decimal("-0.05")
        assert sqm._spec_dec("1.2345", "spec") == Decimal("1.2345")
        assert_422(sqm._spec_dec, "1.23456", "spec")
        assert_422(sqm._spec_dec, "99999999999", "spec")  # 11 int digits > (14,4)

    def test_date_or_none(self):
        assert sqm._date_or_none(None, "d") is None
        assert sqm._date_or_none(date(2026, 1, 2), "d") == date(2026, 1, 2)
        assert sqm._date_or_none(datetime(2026, 1, 2, 23, 59), "d") == date(2026, 1, 2)
        assert sqm._date_or_none(" 2026-01-02 ", "d") == date(2026, 1, 2)
        assert_422(sqm._date_or_none, "02/01/2026", "d")
        assert_422(sqm._date_or_none, "2026-02-30", "d")


# ---------------------------------------------------------------- IQC verdict
def _result(**kw):
    base = dict(check_label="Dim", verdict="OK", is_mandatory=True,
                spec_min=None, spec_max=None, measured_value=None)
    base.update(kw)
    return NS(**base)


def _iqc(mode="NORMAL", results=None, photos=None, rejected=0, inspected=10,
         expiry=None, supplier_status="APPROVED", grn=None):
    supplier = NS(approval_status=supplier_status)
    batch = NS(expiry_date=expiry, grn=grn, supplier=supplier,
               supplier_material=None, qty_received=100)
    return NS(batch=batch, supplier=supplier, inspection_mode=mode,
              results=[_result()] if results is None else results,
              photos=photos or [], rejected_qty=rejected,
              inspected_qty=inspected, sample_qty=inspected)


def _codes(reasons):
    return [r["code"] for r in reasons]


class TestModeAndExpiry:
    def test_mode_defaults_tightened_without_asl(self):
        # Waiver lot with no ASL mapping: strictest mode, never SKIP_LOT.
        assert sqm.mode_for_batch(NS(supplier_material=None)) == "TIGHTENED"
        assert sqm.mode_for_batch(NS()) == "TIGHTENED"
        mat = NS(inspection_mode="SKIP_LOT")
        assert sqm.mode_for_batch(NS(supplier_material=mat)) == "SKIP_LOT"
        mat2 = NS(inspection_mode=None)
        assert sqm.mode_for_batch(NS(supplier_material=mat2)) == "TIGHTENED"

    def test_batch_expired_boundary(self):
        on = date(2026, 6, 1)
        assert sqm.batch_expired(NS(expiry_date=None), on=on) is False
        assert sqm.batch_expired(NS(expiry_date=on), on=on) is False  # expiry day usable
        assert sqm.batch_expired(NS(expiry_date=date(2026, 5, 31)), on=on) is True
        assert sqm.batch_expired(
            NS(expiry_date=datetime(2026, 5, 31, 23, 0)), on=on) is True

    @pytest.mark.parametrize("spec_min,spec_max,measured,claimed,expected", [
        (Decimal("9"), Decimal("11"), Decimal("8.999"), "OK", ("NG", True)),
        (Decimal("9"), Decimal("11"), Decimal("11.001"), "OK", ("NG", True)),
        (Decimal("9"), Decimal("11"), Decimal("9"), "OK", ("OK", False)),
        (Decimal("9"), Decimal("11"), Decimal("11"), "OK", ("OK", False)),
        (None, Decimal("11"), Decimal("1"), "NA", ("NA", False)),
        (Decimal("9"), None, None, "OK", ("OK", False)),
        (None, None, Decimal("999"), "NG", ("NG", False)),
    ])
    def test_forced_verdict(self, spec_min, spec_max, measured, claimed, expected):
        assert sqm._forced_verdict(spec_min, spec_max, measured, claimed) == expected

    def test_norm_label(self):
        assert sqm._norm_label("  Outer   Diameter ") == "outer diameter"
        assert sqm._norm_label(None) == ""
        assert sqm._norm_label("STRASSE") == "strasse"


class TestComputeIqcVerdict:
    def test_normal_all_ok_accepted(self):
        verdict, reasons = sqm.compute_iqc_verdict(_iqc())
        assert verdict == "ACCEPTED"
        assert _codes(reasons) == ["ALL_CHECKS_OK"]

    def test_mandatory_ng_rejects(self):
        v, r = sqm.compute_iqc_verdict(_iqc(results=[_result(verdict="NG")]))
        assert v == "REJECTED" and "MANDATORY_CHECK_NG" in _codes(r)

    def test_non_mandatory_ng_normal_holds_not_rejects(self):
        v, r = sqm.compute_iqc_verdict(_iqc(results=[
            _result(), _result(check_label="Paint", verdict="NG", is_mandatory=False)]))
        assert v == "ON_HOLD" and "CHECK_NG" in _codes(r)

    def test_non_mandatory_ng_tightened_rejects(self):
        v, r = sqm.compute_iqc_verdict(_iqc(
            mode="TIGHTENED",
            results=[_result(), _result(verdict="NG", is_mandatory=False)],
            photos=[NS(kind="COA"), NS(kind="LABEL")]))
        assert v == "REJECTED" and "TIGHTENED_CHECK_NG" in _codes(r)

    def test_out_of_spec_measured_forces_ng_despite_ok_claim(self):
        v, r = sqm.compute_iqc_verdict(_iqc(results=[_result(
            spec_min=Decimal("9"), spec_max=Decimal("11"),
            measured_value=Decimal("12"), verdict="OK")]))
        assert v == "REJECTED"
        assert any("measured out of spec" in x["message"] for x in r)

    def test_mandatory_na_holds_and_no_ok_checks(self):
        v, r = sqm.compute_iqc_verdict(_iqc(results=[_result(verdict="NA")]))
        assert v == "ON_HOLD"
        assert "MANDATORY_CHECK_NA" in _codes(r)
        assert "NO_OK_CHECKS" in _codes(r)

    def test_non_mandatory_na_normal_is_acceptable(self):
        v, _ = sqm.compute_iqc_verdict(_iqc(results=[
            _result(), _result(verdict="NA", is_mandatory=False)]))
        assert v == "ACCEPTED"

    def test_numeric_mandatory_without_measured_holds(self):
        v, r = sqm.compute_iqc_verdict(_iqc(results=[
            _result(spec_min=Decimal("9"), measured_value=None)]))
        assert v == "ON_HOLD" and "MEASURED_VALUE_MISSING" in _codes(r)

    def test_any_rejected_sample_qty_rejects(self):
        v, r = sqm.compute_iqc_verdict(_iqc(rejected=Decimal("0.001")))
        assert v == "REJECTED" and "SAMPLE_REJECTS" in _codes(r)

    def test_expired_lot_rejects_even_all_ok(self):
        v, r = sqm.compute_iqc_verdict(_iqc(expiry=date(2020, 1, 1)))
        assert v == "REJECTED" and "MATERIAL_EXPIRED" in _codes(r)

    @pytest.mark.parametrize("status", ["PROBATION", "INACTIVE", "PENDING", "SUSPENDED"])
    def test_unapproved_supplier_holds_never_accepts(self, status):
        v, r = sqm.compute_iqc_verdict(_iqc(supplier_status=status))
        assert v == "ON_HOLD" and "SUPPLIER_NOT_APPROVED" in _codes(r)

    @pytest.mark.parametrize("status", ["APPROVED", "CONDITIONAL"])
    def test_approved_or_conditional_supplier_accepts(self, status):
        assert sqm.compute_iqc_verdict(_iqc(supplier_status=status))[0] == "ACCEPTED"

    def test_qm_waiver_grn_bypasses_supplier_block(self):
        grn = NS(coa_object_key=None, waiver_by="qm-id", waiver_reason="line stop")
        v, _ = sqm.compute_iqc_verdict(_iqc(supplier_status="PROBATION", grn=grn))
        assert v == "ACCEPTED"

    def test_waiver_without_reason_does_not_bypass(self):
        grn = NS(coa_object_key=None, waiver_by="qm-id", waiver_reason=None)
        assert sqm._supplier_accept_block(
            NS(grn=grn), NS(approval_status="PROBATION")) == "PROBATION"
        assert sqm._supplier_accept_block(None, None) is None

    def test_skip_lot_no_results_needs_coa(self):
        v, r = sqm.compute_iqc_verdict(_iqc(mode="SKIP_LOT", results=[]))
        assert v == "ON_HOLD" and "COA_MISSING" in _codes(r)
        v2, _ = sqm.compute_iqc_verdict(_iqc(
            mode="SKIP_LOT", results=[], photos=[NS(kind="COA")]))
        assert v2 == "ACCEPTED"

    def test_grn_coa_counts_as_coa(self):
        grn = NS(coa_object_key="sqm/coa.pdf", waiver_by=None, waiver_reason=None)
        assert sqm._coa_present(_iqc(grn=grn)) is True
        assert sqm._coa_present(_iqc()) is False

    def test_tightened_needs_evidence_photo_not_just_coa(self):
        v, r = sqm.compute_iqc_verdict(_iqc(
            mode="TIGHTENED", photos=[NS(kind="COA")]))
        assert v == "ON_HOLD" and "PHOTO_MISSING" in _codes(r)
        v2, _ = sqm.compute_iqc_verdict(_iqc(
            mode="TIGHTENED", photos=[NS(kind="COA"), NS(kind="DEFECT")]))
        assert v2 == "ACCEPTED"

    def test_reject_severity_wins_over_hold(self):
        v, _ = sqm.compute_iqc_verdict(_iqc(
            mode="SKIP_LOT", results=[_result(verdict="NG")]))  # NG + COA missing
        assert v == "REJECTED"


class TestValidateIqcQtys:
    def test_valid_qtys_pass(self):
        sqm._validate_iqc_qtys(_iqc())  # no raise

    def test_rejected_cannot_exceed_inspected(self):
        assert_422(sqm._validate_iqc_qtys, _iqc(rejected=11, inspected=10))

    def test_sample_and_inspected_capped_by_lot_qty(self):
        iqc = _iqc()
        iqc.sample_qty = 101
        assert_422(sqm._validate_iqc_qtys, iqc)
        iqc = _iqc()
        iqc.inspected_qty = 101
        iqc.rejected_qty = 0
        assert_422(sqm._validate_iqc_qtys, iqc)

    def test_stored_qty_revalidated_strictly(self):
        iqc = _iqc()
        iqc.sample_qty = Decimal("1.0001")
        assert_422(sqm._validate_iqc_qtys, iqc)


# ---------------------------------------------------------------- scorecard maths
class TestScorecardMaths:
    def test_period_bounds_date_strings_whole_days(self):
        start, end = sqm._period_bounds("2026-01-01", "2026-01-31")
        assert start == datetime(2026, 1, 1, tzinfo=UTC)
        assert end == datetime(2026, 2, 1, tzinfo=UTC)  # end-exclusive

    def test_period_bounds_same_day_is_one_day_window(self):
        start, end = sqm._period_bounds("2026-01-15", "2026-01-15")
        assert end - start == timedelta(days=1)

    def test_period_bounds_open_ended_and_empty(self):
        assert sqm._period_bounds(None, None) == (None, None)
        assert sqm._period_bounds("", "") == (None, None)
        start, end = sqm._period_bounds(date(2026, 3, 1), None)
        assert start == datetime(2026, 3, 1, tzinfo=UTC) and end is None

    def test_period_bounds_datetime_z_and_naive(self):
        start, end = sqm._period_bounds(
            "2026-01-01T05:30:00Z", datetime(2026, 2, 1, 0, 0))
        assert start == datetime(2026, 1, 1, 5, 30, tzinfo=UTC)
        assert end == datetime(2026, 2, 1, tzinfo=UTC)  # naive assumed UTC

    @pytest.mark.parametrize("args", [
        ("2026-13-01", None), (None, "not-a-date"),
        ("2026-02-01", "2026-01-01"),
        (datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 1, 1, tzinfo=UTC)),
    ])
    def test_period_bounds_invalid_is_422_never_ignored(self, args):
        assert_422(sqm._period_bounds, *args)

    def test_round_none_and_digits(self):
        assert sqm._round(None) is None
        assert sqm._round(Decimal("1.005"), 2) == round(1.005, 2)
        assert sqm._round("3.14159", 3) == 3.142

    @pytest.mark.parametrize("status", ["PENDING_IQC", "ON_HOLD", "ACCEPTED", "RELEASED"])
    def test_effective_status_past_expiry_is_expired(self, status):
        batch = NS(iqc_status=status, expiry_date=date(2026, 1, 1))
        assert sqm._effective_lot_status(
            batch, datetime(2026, 1, 2, tzinfo=UTC)) == "EXPIRED"

    @pytest.mark.parametrize("status", ["CONSUMED", "REJECTED", "RETURNED", "EXPIRED"])
    def test_effective_status_decided_keeps_status(self, status):
        batch = NS(iqc_status=status, expiry_date=date(2026, 1, 1))
        assert sqm._effective_lot_status(
            batch, datetime(2026, 6, 1, tzinfo=UTC)) == status

    def test_effective_status_expiry_uses_ist_date(self):
        # 2026-01-01 19:00 UTC is already 2026-01-02 in IST: a lot
        # expiring 2026-01-01 is EXPIRED for the scorecard/release gate.
        batch = NS(iqc_status="ACCEPTED", expiry_date=date(2026, 1, 1))
        assert sqm._effective_lot_status(
            batch, datetime(2026, 1, 1, 19, 0, tzinfo=UTC)) == "EXPIRED"
        assert sqm._effective_lot_status(
            batch, datetime(2026, 1, 1, 18, 29, tzinfo=UTC)) == "ACCEPTED"
        no_expiry = NS(iqc_status="ACCEPTED", expiry_date=None)
        assert sqm._effective_lot_status(
            no_expiry, datetime(2030, 1, 1, tzinfo=UTC)) == "ACCEPTED"

    def test_lot_period_date_prefers_decided_at(self):
        decided = datetime(2026, 2, 1, tzinfo=UTC)
        batch = NS(id="b1", iqc_status="ACCEPTED",
                   created_at=datetime(2026, 1, 1, tzinfo=UTC),
                   updated_at=datetime(2026, 1, 20, tzinfo=UTC))
        assert sqm._lot_period_date(batch, {"b1": decided}) == decided
        # Legacy decided row without IQC: updated_at, not GRN created_at.
        assert sqm._lot_period_date(batch, {}) == batch.updated_at
        pending = NS(id="b2", iqc_status="PENDING_IQC",
                     created_at=batch.created_at, updated_at=batch.updated_at)
        assert sqm._lot_period_date(pending, {}) == batch.created_at

    def test_config_disclaimer_demo_vs_official(self):
        demo = NS(is_demo=True, disclaimer="", sop_ref=None)
        assert sqm._config_disclaimer(demo) == sm.SCORECARD_DISCLAIMER
        official_legacy = NS(is_demo=False,
                             disclaimer=sm.SCORECARD_DISCLAIMER, sop_ref="SOP-7")
        out = sqm._config_disclaimer(official_legacy)
        assert out.startswith("Official SOP config (SOP-7)")
        assert "DEMO" not in out
        official_custom = NS(is_demo=False, disclaimer="Plant approved v2",
                             sop_ref="SOP-7")
        assert sqm._config_disclaimer(official_custom) == "Plant approved v2"
        official_bare = NS(is_demo=False, disclaimer="DEMO weights", sop_ref=None)
        assert sqm._config_disclaimer(official_bare).startswith(
            "Official SOP config;")

    def test_num_defaults_types_and_bounds(self):
        assert sqm._num({}, "w", 60.0) == 60.0
        assert sqm._num({"w": None}, "w", 60.0) == 60.0
        assert sqm._num({"w": "3.5"}, "w", 0) == 3.5
        whole = sqm._num({"w": 2.0}, "w", 0, integer=True)
        assert whole == 2 and isinstance(whole, int)
        assert sqm._num({"w": 100}, "w", 0, lo=0, hi=100) == 100.0

    @pytest.mark.parametrize("payload,kwargs", [
        ({"w": True}, {}), ({"w": float("nan")}, {}),
        ({"w": float("inf")}, {}), ({"w": "abc"}, {}),
        ({"w": 2.5}, {"integer": True}),
        ({"w": -1}, {"lo": 0}), ({"w": 101}, {"hi": 100}),
    ])
    def test_num_rejects_bool_nonfinite_fractional_out_of_range(self, payload, kwargs):
        assert_422(sqm._num, payload, "w", 0, **kwargs)

    def test_escape_like_and_month_key_and_aware(self):
        assert sqm._escape_like(r"LOT_%\A") == r"LOT\_\%\\A"
        assert sqm._escape_like("plain") == "plain"
        assert sqm._month_key(datetime(2026, 12, 5, tzinfo=UTC)) == "2026-12"
        assert sqm._month_key(None) is None
        naive = datetime(2026, 1, 1, 12, 0)
        assert sqm._aware(naive).tzinfo is UTC
        assert sqm._aware(None) is None


class TestReportExportSafety:
    @pytest.mark.parametrize("value,expected", [
        (None, ""), (True, "TRUE"), (False, "FALSE"), (5, 5), (-5, -5),
        (1.5, 1.5), ("plain", "plain"), ("=SUM(A1:A2)", "'=SUM(A1:A2)"),
        ("  +cmd", "'  +cmd"), ("-5", "'-5"), ("@handle", "'@handle"),
        ("|pipe", "'|pipe"), ("%pct", "'%pct"), ("\t=cmd", "'\t=cmd"),
    ])
    def test_csv_safe_formula_injection(self, value, expected):
        assert sqm.csv_safe(value) == expected

    def test_csv_safe_strips_control_chars_before_check(self):
        assert sqm.csv_safe("\x01\x02=cmd") == "'=cmd"
        assert sqm.csv_safe("a\x07b") == "ab"

    def test_report_csv_bom_crlf_and_escaping(self):
        data = sqm.report_csv({
            "columns": ["supplier", "score"],
            "rows": [{"supplier": "=evil", "score": 91.5},
                     {"supplier": "Acme, Inc"}]})
        assert data.startswith(b"\xef\xbb\xbf")  # utf-8-sig for Excel
        text = data.decode("utf-8-sig")
        assert "'=evil,91.5\r\n" in text
        assert '"Acme, Inc",\r\n' in text  # missing cell -> empty, quoted comma

    def test_pdf_safe_text_symbol_map_and_fallback(self):
        text, replaced = sqm._pdf_safe_text("plain ASCII")
        assert (text, replaced) == ("plain ASCII", False)
        text, replaced = sqm._pdf_safe_text("₹100 ✓ ≥5 ×2 → NG ✗")
        assert text == "Rs. 100 OK >=5 x2 -> NG NG" and replaced is True
        text, replaced = sqm._pdf_safe_text("हिंदी")
        assert set(text) == {"?"} and replaced is True
        assert sqm._pdf_safe_text(None) == ("", False)


# ---------------------------------------------------------------- patrol shifts
class TestPatrolShifts:
    def test_validate_adjacent_and_overnight_roster_ok(self):
        out = patrol._validate_shifts([
            {"name": " A ", "start": "6:00", "end": "14:00"},
            {"name": "B", "start": "14:00", "end": "22:00"},
            {"name": "C", "start": "22:00", "end": "06:00"}])
        assert out[0] == {"name": "A", "start": "06:00", "end": "14:00"}
        assert len(out) == 3

    @pytest.mark.parametrize("shifts", [
        [], None, "A", [{}], [{"name": "A", "start": "06:00", "end": "06:00"}],
        [{"name": "A", "start": "25:00", "end": "14:00"}],
        [{"name": "A", "start": "06:00", "end": "14:00"},
         {"name": "A", "start": "14:00", "end": "22:00"}],          # duplicate name
        [{"name": "A", "start": "06:00", "end": "15:00"},
         {"name": "B", "start": "14:00", "end": "22:00"}],          # plain overlap
        [{"name": "C", "start": "22:00", "end": "06:00"},
         {"name": "D", "start": "05:00", "end": "07:00"}],          # overnight wrap overlap
        [{"name": "x" * 65, "start": "06:00", "end": "14:00"}],
        ["not-a-dict"],
    ])
    def test_validate_shifts_rejects(self, shifts):
        assert_422(patrol._validate_shifts, shifts)

    def test_shift_instance_overnight_ist_to_utc(self):
        start, end = patrol.shift_instance(
            {"name": "C", "start": "22:00", "end": "06:00"}, date(2026, 1, 1))
        assert start == datetime(2026, 1, 1, 16, 30, tzinfo=UTC)
        assert end == datetime(2026, 1, 2, 0, 30, tzinfo=UTC)
        start, end = patrol.shift_instance(
            {"name": "A", "start": "06:00", "end": "14:00"}, date(2026, 1, 1))
        assert (start, end) == (datetime(2026, 1, 1, 0, 30, tzinfo=UTC),
                                datetime(2026, 1, 1, 8, 30, tzinfo=UTC))

    def test_shift_windows_tiles_and_clips_last(self):
        start = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)
        windows = patrol.shift_windows(start, start + timedelta(hours=5), 120)
        assert [w[1] - w[0] for w in windows] == [
            timedelta(hours=2), timedelta(hours=2), timedelta(hours=1)]
        assert windows[-1][1] == start + timedelta(hours=5)
        assert patrol.shift_windows(start, start, 120) == []

    def test_active_shift_overnight_from_previous_ist_day(self):
        config = NS(shifts_json=[
            {"name": "A", "start": "06:00", "end": "14:00"},
            {"name": "C", "start": "22:00", "end": "06:00"}])
        # 2026-01-01 20:00 UTC = 2026-01-02 01:30 IST, inside Shift C
        # that started on IST 2026-01-01.
        hit = patrol.active_shift(config, datetime(2026, 1, 1, 20, 0, tzinfo=UTC))
        assert hit is not None and hit[0]["name"] == "C"
        # 14:30 UTC = 20:00 IST: gap between A and C generates nothing.
        assert patrol.active_shift(
            config, datetime(2026, 1, 1, 14, 30, tzinfo=UTC)) is None
        assert patrol.active_shift(NS(shifts_json=[]),
                                   datetime(2026, 1, 1, tzinfo=UTC)) is None


# ---------------------------------------------------------------- containment
class TestContainmentGuards:
    @pytest.mark.parametrize("value,unit,expected", [
        (5, "PCS", "5.000"), (Decimal("2.5"), "KG", "2.500"),
        (1.005, "KG", "1.005"), (0, None, "0.000"),
        ("99999999999.999", None, None),  # string: rejected below
    ])
    def test_qty_accepts(self, value, unit, expected):
        if expected is None:
            assert_422(ct._qty, value, unit=unit)
        else:
            assert ct._qty(value, unit=unit) == Decimal(expected)

    @pytest.mark.parametrize("value,unit", [
        (True, None), (None, None), ("5", None), (1.0001, "KG"),
        (2.5, "PCS"), (2.5, "BIN"), (float("inf"), "KG"),
        (float("nan"), "KG"), (Decimal("100000000000"), None),
        ([5], None),
    ])
    def test_qty_rejects(self, value, unit):
        assert_422(ct._qty, value, unit=unit)

    def test_resolve_qty_alias(self):
        assert ct._resolve_qty_alias({"qty_initial": 5}, "qty_initial", "qty") == 5
        assert ct._resolve_qty_alias({"qty": 5}, "qty_initial", "qty") == 5
        assert ct._resolve_qty_alias(
            {"qty_initial": 5, "qty": 5.0}, "qty_initial", "qty") == 5
        assert ct._resolve_qty_alias({}, "qty_initial", "qty") is None
        assert_422(ct._resolve_qty_alias,
                   {"qty_initial": 5, "qty": 6}, "qty_initial", "qty")

    @pytest.mark.parametrize("key", [
        "containment/2026/abc.jpg", "a.jpg", "x/y-z_1.png",
    ])
    def test_photo_key_accepts_plain_relative(self, key):
        assert ct._photo_key(key) == key
        assert ct._photo_key(None) is None
        assert ct._photo_key("   ") is None

    @pytest.mark.parametrize("key", [
        "/etc/passwd", "../secret.jpg", "a/../b.jpg", "a//b.jpg",
        "a/./b.jpg", r"a\b.jpg", "C:/windows.jpg", "http://x/y.jpg",
        "a.jpg?dl=1", "a.jpg#frag", "a b.jpg", " a.jpg", "%2e%2e/secret.jpg",
        "%2fetc/passwd", "a/%2e%2e/b.jpg", 123, "x" * 513,
    ])
    def test_photo_key_rejects_traversal_and_escapes(self, key):
        assert_422(ct._photo_key, key)

    def test_require_event_version(self):
        assert ct._require_event_version(
            {"client_event_id": " evt-1 ", "expected_version": 3}) == ("evt-1", 3)
        for payload in [{}, {"client_event_id": "e"},
                        {"client_event_id": "e", "expected_version": 0},
                        {"client_event_id": "e", "expected_version": True},
                        {"client_event_id": "e", "expected_version": "3"},
                        {"client_event_id": "  ", "expected_version": 1}]:
            assert_422(ct._require_event_version, payload)

    def test_hold_in_event_id_no_prefix_collision(self):
        prefix = "x" * 200
        a = ct._hold_in_event_id(prefix + "-a")
        b = ct._hold_in_event_id(prefix + "-b")
        assert a != b and a.startswith("hold-in:") and len(a) == len("hold-in:") + 64
        assert ct._hold_in_event_id(prefix + "-a") == a  # deterministic


# ---------------------------------------------------------------- NCR / 8D
class TestNcrRules:
    @staticmethod
    def _whys(spec):
        return [NS(level=level, is_root_cause=root) for level, root in spec]

    def test_whys_valid_contiguous_root_deepest(self):
        assert ncr._whys_valid(self._whys([(1, False), (2, False), (3, True)]))
        assert ncr._whys_valid(
            self._whys([(1, False), (2, True)]), minimum=2)

    @pytest.mark.parametrize("spec", [
        [(1, False), (2, True)],                       # below minimum 3
        [(1, False), (3, False), (4, True)],           # gap
        [(2, False), (3, False), (4, True)],           # not from 1
        [(1, False), (2, False), (3, False)],          # no root
        [(1, True), (2, False), (3, False)],           # root not deepest
        [(1, False), (2, True), (3, True)],            # two roots
        [(3, True), (2, False), (1, False)],           # unordered
    ])
    def test_whys_invalid(self, spec):
        assert ncr._whys_valid(self._whys(spec)) is False

    def _record(self, status, is_scar=False):
        return NS(effectiveness_status=status, effectiveness_note="n",
                  effectiveness_checked_by="u", effectiveness_checked_at="t",
                  is_scar=is_scar, effectiveness_clean_lots_count=2,
                  effectiveness_started_at="s")

    def test_invalidate_pass_resets_and_scar_monitoring(self):
        rec = self._record("PASS", is_scar=True)
        assert ncr._invalidate_effectiveness(rec) is True
        assert rec.effectiveness_status == "NOT_CHECKED"
        assert rec.effectiveness_clean_lots_count == 0
        assert rec.effectiveness_started_at is None

    def test_invalidate_fail_only_cleared_by_new_corrective(self):
        rec = self._record("FAIL")
        assert ncr._invalidate_effectiveness(rec) is False
        assert rec.effectiveness_status == "FAIL"
        assert ncr._invalidate_effectiveness(rec, clear_fail=True) is True
        assert rec.effectiveness_status == "NOT_CHECKED"

    def test_invalidate_not_checked_is_noop(self):
        rec = self._record("NOT_CHECKED")
        assert ncr._invalidate_effectiveness(rec, clear_fail=True) is False

    def test_requires_full_legacy_scar(self):
        assert ncr._requires_full(NS(requires_full_8d=True, is_scar=False,
                                     scar_discipline=None))
        assert ncr._requires_full(NS(requires_full_8d=False, is_scar=True,
                                     scar_discipline="FULL_8D"))
        assert not ncr._requires_full(NS(requires_full_8d=False, is_scar=True,
                                         scar_discipline="LIGHT"))
        assert not ncr._requires_full(NS(requires_full_8d=False, is_scar=False,
                                         scar_discipline="FULL_8D"))

    def test_parse_date_and_overdue(self):
        assert ncr._parse_date(None, "due") is None
        assert ncr._parse_date("", "due") is None
        assert ncr._parse_date("2026-01-02T10:00:00", "due") == date(2026, 1, 2)
        assert ncr._parse_date(date(2026, 1, 2), "due") == date(2026, 1, 2)
        assert_422(ncr._parse_date, "tomorrow", "due")
        assert ncr._overdue(date(2020, 1, 1), "OPEN") is True
        assert ncr._overdue(date(2020, 1, 1), "VERIFIED") is False
        assert ncr._overdue(date(2999, 1, 1), "IN_PROGRESS") is False
        assert ncr._overdue(None, "OPEN") is False


# ---------------------------------------------------------------- changeover
def _changeover(status="DRAFT", missing=(), barcode=True, photos=(),
                old=True, bins=True):
    return NS(status=status, barcode_match_ok=barcode,
              photos=[NS(photo_kind=k, sha256=s, id=i)
                      for i, (k, s) in enumerate(photos)],
              old_stock_removed=old, bins_labels_purged=bins,
              missing_checks=lambda: list(missing))


class TestChangeoverRules:
    def test_derive_status_transitions(self):
        rec = _changeover(missing=(), barcode=True)
        co._derive_status(rec)
        assert rec.status == "SETUP_VERIFIED"
        rec = _changeover(missing=("material_verified",), barcode=False)
        co._derive_status(rec)
        assert rec.status == "LINE_CLEARED"
        rec = _changeover(missing=("old_stock_removed",), barcode=False,
                          old=False)
        co._derive_status(rec)
        assert rec.status == "DRAFT"

    @pytest.mark.parametrize("status", ["CLEARED", "BLOCKED", "CANCELLED"])
    def test_derive_status_frozen_states_untouched(self, status):
        rec = _changeover(status=status, missing=(), barcode=True)
        co._derive_status(rec)
        assert rec.status == status

    def test_clear_blockers_all_clear(self):
        rec = _changeover(photos=[("EMPTY_LINE", "a" * 64),
                                  ("NEW_LABEL", "b" * 64)])
        assert co.clear_blockers(rec) == []

    def test_clear_blockers_duplicate_sha_counts_once(self):
        # Same bytes cannot be both empty-line and new-label proof.
        rec = _changeover(photos=[("EMPTY_LINE", "a" * 64),
                                  ("NEW_LABEL", "a" * 64)])
        blockers = co.clear_blockers(rec)
        assert "photos:min_2" in blockers
        assert "photos:duplicate_sha" in blockers

    def test_clear_blockers_missing_pieces_named(self):
        rec = _changeover(missing=("poka_yoke_checked",), barcode=False,
                          photos=[("EMPTY_LINE", "a" * 64)])
        blockers = co.clear_blockers(rec)
        assert "check:poka_yoke_checked" in blockers
        assert "barcode_match_ok" in blockers
        assert "photo:NEW_LABEL" in blockers
        assert "photos:min_2" in blockers


# ---------------------------------------------------------------- release gate
class TestReleaseGateHelpers:
    def test_norm_lot(self):
        assert rg._norm_lot("  LOT-9 ") == "lot-9"
        assert rg._norm_lot(None) == ""
        assert rg._norm_lot("") == ""

    def _policy(self, is_demo, **overrides):
        values = {k: v for k, v in rg.DEMO_VALIDITY_POLICY.items()
                  if k != "note"}
        values.update(overrides)
        return NS(is_demo=is_demo, **values), values

    def test_policy_is_demo_unchanged_keeps_flag(self):
        current, values = self._policy(is_demo=False, validity_hours=48)
        assert rg._policy_is_demo(dict(values), current) is False
        current, values = self._policy(is_demo=True)
        assert rg._policy_is_demo(dict(values), current) is True

    def test_policy_is_demo_changed_values(self):
        current, values = self._policy(is_demo=False, validity_hours=48)
        demo_values = {k: v for k, v in rg.DEMO_VALIDITY_POLICY.items()
                       if k != "note"}
        assert rg._policy_is_demo(demo_values, current) is True
        changed = dict(demo_values, validity_hours=72)
        assert rg._policy_is_demo(changed, current) is False

    def test_stamp_valid_until_non_fpa_never_stamped(self):
        insp = NS(inspection_kind="PATROL", valid_until=None)
        assert rg.stamp_valid_until(None, insp) is None
        assert insp.valid_until is None

    def test_stamp_valid_until_existing_stamp_never_rewritten(self):
        stamp = datetime(2026, 1, 2, 12, 0)  # naive SQLite shape
        insp = NS(inspection_kind="FPA", valid_until=stamp)
        out = rg.stamp_valid_until(None, insp)
        assert out == stamp.replace(tzinfo=UTC)
        assert insp.valid_until is stamp
