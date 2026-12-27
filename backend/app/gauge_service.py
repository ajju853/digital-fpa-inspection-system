"""Gauge calibration rules — the single backend enforcement point.

Used by routers_gauges (master data / reports) and by the inspection
checkpoint save + submit gates (routers_inspections), so an expired or
inactive gauge is blocked by the API itself, never only by UI hiding.
There is deliberately NO inspector bypass / override parameter anywhere.

Checkpoint-side configuration (Quality Engineer input, stored in the
existing CheckpointVersion.config JSON and frozen into each inspection
checkpoint snapshot at creation):

    {
      "gauge_required": true,
      "gauge_types": ["Micrometer", "Vernier Caliper"],   // optional
      "gauge_range": {"min": 0, "max": 25, "unit": "mm"} // optional
    }

- gauge_required: a result for this checkpoint is only accepted with a
  valid gauge attached.
- gauge_types: if present, the gauge's type must be one of these
  (case-insensitive).
- gauge_range: if present, the gauge's configured range must cover it
  (same unit). Without it, the checkpoint numeric_min/numeric_max +
  unit are used for the coverage check when both are configured.
- A measurement value outside the gauge's own range is always blocked.

No calibration interval, approved type list or range is invented here:
everything above is company/QM/QE configuration.

Calibration due dates are plant-local calendar dates: expiry is judged
on the Asia/Kolkata date, never UTC (DEF-001). During Shift C
00:00-05:30 IST the UTC date is still yesterday, so a UTC-based check
kept a gauge usable for up to 5.5 hours after its due date had passed
on the shop floor.
"""
import uuid
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from .deps import ApiError
from .gauge_models import Gauge, GaugeCalibrationRecord, GaugeUsage

EXPIRED_MESSAGE = ("Calibration Expired — This gauge cannot be used "
                   "for this inspection.")

# Derived calibration statuses (never stored).
STATUS_VALID = "VALID"
STATUS_EXPIRED = "EXPIRED"
STATUS_INACTIVE = "INACTIVE"
STATUS_NO_CALIBRATION = "NO_CALIBRATION"


PLANT_TZ = ZoneInfo("Asia/Kolkata")


def today_ist(now: datetime | None = None) -> date:
    """Current plant-local (Asia/Kolkata) calendar date.

    ``now`` may be any aware datetime (tests freeze Shift-C instants);
    a naive value is assumed to already be plant-local wall time.
    """
    if now is None:
        now = datetime.now(timezone.utc)
    if now.tzinfo is None:
        return now.date()
    return now.astimezone(PLANT_TZ).date()


def calibration_status(gauge: Gauge, as_of: date | None = None) -> str:
    """VALID through the due date inclusive; EXPIRED from the next
    plant-local (Asia/Kolkata) day."""
    if not gauge.is_active:
        return STATUS_INACTIVE
    if gauge.calibration_due_date is None:
        return STATUS_NO_CALIBRATION
    if (as_of or today_ist()) > gauge.calibration_due_date:
        return STATUS_EXPIRED
    return STATUS_VALID


def days_until_due(gauge: Gauge, as_of: date | None = None) -> int | None:
    if gauge.calibration_due_date is None:
        return None
    return (gauge.calibration_due_date - (as_of or today_ist())).days


def gauge_config(snapshot: dict | None) -> dict:
    cfg = (snapshot or {}).get("config") or {}
    return cfg if isinstance(cfg, dict) else {}


def gauge_required(snapshot: dict | None) -> bool:
    return bool(gauge_config(snapshot).get("gauge_required"))


def _num(value) -> float | None:
    return float(value) if value is not None else None


def validate_gauge_for_checkpoint(gauge: Gauge, snapshot: dict | None,
                                  measurement_value=None,
                                  measurement_unit: str | None = None,
                                  as_of: date | None = None) -> None:
    """Raise ApiError if this gauge may not be used for this checkpoint
    measurement right now. Called BEFORE any mutation is committed."""
    status = calibration_status(gauge, as_of)
    if status == STATUS_INACTIVE:
        raise ApiError(422, "GAUGE_INACTIVE",
                       f"Gauge {gauge.code} is inactive and cannot be used "
                       "for this inspection.",
                       {"fields": {"gauge_id": ["inactive"]},
                        "gauge_code": gauge.code})
    if status == STATUS_EXPIRED:
        raise ApiError(422, "CALIBRATION_EXPIRED", EXPIRED_MESSAGE,
                       {"fields": {"gauge_id": ["calibration expired"]},
                        "gauge_code": gauge.code,
                        "calibration_due_date":
                            gauge.calibration_due_date.isoformat()})
    if status == STATUS_NO_CALIBRATION:
        raise ApiError(422, "GAUGE_NOT_CALIBRATED",
                       f"Gauge {gauge.code} has no calibration record and "
                       "cannot be used for this inspection.",
                       {"fields": {"gauge_id": ["no calibration record"]},
                        "gauge_code": gauge.code})

    cfg = gauge_config(snapshot)
    approved_types = cfg.get("gauge_types")
    if approved_types:
        allowed = [str(t).strip().lower() for t in approved_types]
        if gauge.gauge_type.strip().lower() not in allowed:
            raise ApiError(
                422, "GAUGE_TYPE_NOT_APPROVED",
                f"Gauge type '{gauge.gauge_type}' is not approved for this "
                f"checkpoint (approved: {', '.join(map(str, approved_types))}).",
                {"fields": {"gauge_id": ["type not approved"]},
                 "gauge_code": gauge.code})

    # Range coverage: explicit gauge_range config wins, else the
    # checkpoint numeric limits when both ends are configured.
    snap = snapshot or {}
    req = cfg.get("gauge_range") if isinstance(cfg.get("gauge_range"), dict) else None
    req_min = _num(req.get("min")) if req else _num(snap.get("numeric_min"))
    req_max = _num(req.get("max")) if req else _num(snap.get("numeric_max"))
    req_unit = (req.get("unit") if req else snap.get("unit")) or None
    if req_min is not None and req_max is not None:
        if req_unit and gauge.range_unit and \
                str(req_unit).strip().lower() != gauge.range_unit.strip().lower():
            raise ApiError(
                422, "GAUGE_RANGE_NOT_APPROVED",
                f"Gauge {gauge.code} range unit '{gauge.range_unit}' does "
                f"not match the checkpoint unit '{req_unit}'.",
                {"fields": {"gauge_id": ["range unit mismatch"]},
                 "gauge_code": gauge.code})
        gmin, gmax = _num(gauge.range_min), _num(gauge.range_max)
        if gmin is None or gmax is None or gmin > req_min or gmax < req_max:
            raise ApiError(
                422, "GAUGE_RANGE_NOT_APPROVED",
                f"Gauge {gauge.code} range does not cover the checkpoint "
                f"range {req_min}–{req_max} {req_unit or ''}.".strip(),
                {"fields": {"gauge_id": ["range does not cover checkpoint"]},
                 "gauge_code": gauge.code})

    if measurement_value is not None:
        value = float(measurement_value)
        if measurement_unit and gauge.range_unit and \
                measurement_unit.strip().lower() != gauge.range_unit.strip().lower():
            raise ApiError(
                422, "GAUGE_UNIT_MISMATCH",
                f"Measurement unit '{measurement_unit}' does not match "
                f"gauge {gauge.code} unit '{gauge.range_unit}'.",
                {"fields": {"measurement_unit": ["unit mismatch"]},
                 "gauge_code": gauge.code})
        gmin, gmax = _num(gauge.range_min), _num(gauge.range_max)
        if (gmin is not None and value < gmin) or \
                (gmax is not None and value > gmax):
            raise ApiError(
                422, "MEASUREMENT_OUT_OF_GAUGE_RANGE",
                f"Measurement {value} is outside gauge {gauge.code} range "
                f"{gmin}–{gmax} {gauge.range_unit or ''}.".strip(),
                {"fields": {"numeric_value": ["outside gauge range"]},
                 "gauge_code": gauge.code})


def current_calibration_record(db: Session, gauge: Gauge) -> GaugeCalibrationRecord | None:
    return (db.query(GaugeCalibrationRecord)
            .filter_by(gauge_id=gauge.id)
            .order_by(GaugeCalibrationRecord.calibration_date.desc(),
                      GaugeCalibrationRecord.created_at.desc())
            .first())


def usage_snapshot(gauge: Gauge, record: GaugeCalibrationRecord | None,
                   as_of: date | None = None) -> dict:
    """Frozen validity snapshot stored on the usage row at accept time."""
    return {
        "gauge_id": str(gauge.id),
        "gauge_code": gauge.code,
        "gauge_name": gauge.name,
        "gauge_type": gauge.gauge_type,
        "serial_number": gauge.serial_number,
        "range_min": _num(gauge.range_min),
        "range_max": _num(gauge.range_max),
        "range_unit": gauge.range_unit,
        "resolution": _num(gauge.resolution),
        "resolution_unit": gauge.resolution_unit,
        "certificate_number": (record.certificate_number if record
                               else gauge.certificate_number),
        "calibration_record_id": str(record.id) if record else None,
        "last_calibration_date": (
            gauge.last_calibration_date.isoformat()
            if gauge.last_calibration_date else None),
        "calibration_due_date": (
            gauge.calibration_due_date.isoformat()
            if gauge.calibration_due_date else None),
        "calibration_status_at_use": calibration_status(gauge, as_of),
        "is_active_at_use": gauge.is_active,
    }


def record_usage(db: Session, *, gauge: Gauge, inspection_id: uuid.UUID,
                 checkpoint_id: uuid.UUID,
                 inspection_checkpoint_id: uuid.UUID,
                 measurement_value, measurement_unit: str | None,
                 used_by: uuid.UUID | None) -> GaugeUsage:
    """Upsert the (single) usage row for a checkpoint result in a DRAFT.
    Caller must have validated the gauge first."""
    record = current_calibration_record(db, gauge)
    row = (db.query(GaugeUsage)
           .filter_by(inspection_checkpoint_id=inspection_checkpoint_id)
           .first())
    now = datetime.now(timezone.utc)
    if row is None:
        row = GaugeUsage(inspection_id=inspection_id,
                         checkpoint_id=checkpoint_id,
                         inspection_checkpoint_id=inspection_checkpoint_id,
                         gauge_id=gauge.id)
        db.add(row)
    row.gauge_id = gauge.id
    row.calibration_record_id = record.id if record else None
    row.measurement_value = measurement_value
    row.measurement_unit = measurement_unit
    row.snapshot = usage_snapshot(gauge, record)
    row.used_by = used_by
    row.used_at = now
    return row


def gauge_out(gauge: Gauge, as_of: date | None = None) -> dict:
    status = calibration_status(gauge, as_of)
    return {
        "id": str(gauge.id),
        "code": gauge.code,
        "name": gauge.name,
        "gauge_type": gauge.gauge_type,
        "serial_number": gauge.serial_number,
        "range_min": _num(gauge.range_min),
        "range_max": _num(gauge.range_max),
        "range_unit": gauge.range_unit,
        "resolution": _num(gauge.resolution),
        "resolution_unit": gauge.resolution_unit,
        "certificate_number": gauge.certificate_number,
        "last_calibration_date": (gauge.last_calibration_date.isoformat()
                                  if gauge.last_calibration_date else None),
        "calibration_due_date": (gauge.calibration_due_date.isoformat()
                                 if gauge.calibration_due_date else None),
        "calibration_status": status,
        "days_until_due": days_until_due(gauge, as_of),
        "is_active": gauge.is_active,
        "usable": status == STATUS_VALID,
        "notes": gauge.notes,
        "version": gauge.version,
        "created_at": gauge.created_at.isoformat() if gauge.created_at else None,
        "updated_at": gauge.updated_at.isoformat() if gauge.updated_at else None,
    }


def calibration_record_out(record: GaugeCalibrationRecord) -> dict:
    return {
        "id": str(record.id),
        "gauge_id": str(record.gauge_id),
        "certificate_number": record.certificate_number,
        "calibration_date": record.calibration_date.isoformat(),
        "due_date": record.due_date.isoformat(),
        "calibrated_by": record.calibrated_by,
        "notes": record.notes,
        "certificate": {
            "file_name": record.certificate_file_name,
            "content_type": record.certificate_content_type,
            "size_bytes": record.certificate_size_bytes,
            "sha256": record.certificate_sha256,
            "version": record.certificate_version or 0,
            "download_url": (
                f"/api/v1/gauges/{record.gauge_id}/calibrations/"
                f"{record.id}/certificate"
                if record.certificate_object_key else None),
        } if record.certificate_object_key else None,
        "recorded_by": str(record.recorded_by) if record.recorded_by else None,
        "created_at": record.created_at.isoformat() if record.created_at else None,
    }


def usage_out(row: GaugeUsage) -> dict:
    return {
        "id": str(row.id),
        "gauge_id": str(row.gauge_id),
        "inspection_id": str(row.inspection_id),
        "checkpoint_id": str(row.checkpoint_id),
        "inspection_checkpoint_id": str(row.inspection_checkpoint_id),
        "calibration_record_id": (str(row.calibration_record_id)
                                  if row.calibration_record_id else None),
        "measurement_value": _num(row.measurement_value),
        "measurement_unit": row.measurement_unit,
        "snapshot": row.snapshot or {},
        "used_by": str(row.used_by) if row.used_by else None,
        "used_at": row.used_at.isoformat() if row.used_at else None,
    }
