"""Request schemas for Quality Intelligence (extra=forbid like the rest
of the API). Responses are plain dicts built by common serializers."""
import math
import uuid
from datetime import date
from typing import Annotated

from pydantic import (Field, StringConstraints, field_validator,
                      model_validator)

from ..schemas import RequestModel


class AlertActionRequest(RequestModel):
    remarks: str | None = Field(default=None, max_length=2000)
    responsible_user_id: uuid.UUID | None = None


class AlertConfigUpdate(RequestModel):
    min_repeat_count: int = Field(ge=2, le=100)
    window_hours: int = Field(ge=1, le=720)
    severity_thresholds: dict[str, int]
    escalation_hours: int = Field(ge=1, le=720)
    surge_multiplier: float = Field(ge=1.0, le=20.0)
    surge_min_count: int = Field(ge=2, le=100)
    area_detection_enabled: bool = True
    responsible_role: str = Field(default="QUALITY_ENGINEER", max_length=32)
    note: str | None = Field(default=None, max_length=1000)

    @field_validator("severity_thresholds")
    @classmethod
    def _check_thresholds(cls, v):
        order = ("LOW", "MEDIUM", "HIGH", "CRITICAL")
        if set(v) != set(order):
            raise ValueError(
                "severity_thresholds must define exactly LOW/MEDIUM/HIGH/CRITICAL")
        thresholds = {k: int(v[k]) for k in order}
        if any(x < 1 for x in thresholds.values()):
            raise ValueError("severity thresholds must be >= 1")
        # Strictly increasing by severity: a non-monotonic map would label
        # a large repeat count with a low severity (e.g. 9 NGs as LOW).
        values = [thresholds[k] for k in order]
        if values != sorted(values) or len(set(values)) != len(values):
            raise ValueError(
                "severity thresholds must strictly increase "
                "LOW < MEDIUM < HIGH < CRITICAL")
        return thresholds

    @field_validator("responsible_role")
    @classmethod
    def _check_role(cls, v):
        if v not in ("INSPECTOR", "QUALITY_ENGINEER", "QUALITY_MANAGER", "ADMINISTRATOR"):
            raise ValueError("unknown role")
        return v


class HealthConfigUpdate(RequestModel):
    weights: dict[str, float]
    bands: list[dict]
    min_inspections: int = Field(ge=1, le=1000)
    note: str | None = Field(default=None, max_length=1000)

    @field_validator("weights")
    @classmethod
    def _check_weights(cls, v):
        required = {"rejection_rate", "repeat_defect_frequency",
                    "ng_checkpoint_severity", "unresolved_alerts"}
        if set(v) != required:
            raise ValueError(f"weights must contain exactly {sorted(required)}")
        # NaN must be rejected explicitly: every NaN comparison is False,
        # so range/sum checks alone wave it through and every health
        # score then computes to NaN (serialized as null).
        if any(isinstance(x, bool) or not math.isfinite(x) or x < 0 or x > 1
               for x in v.values()) or abs(sum(v.values()) - 1.0) > 0.001:
            raise ValueError("weights must be finite, 0..1 and sum to 1.0")
        return v

    @field_validator("bands")
    @classmethod
    def _check_bands(cls, v):
        # Bands must tile 0..100 exactly once with the categories the
        # clients render. Overlapping bands make a score's category
        # depend on sort order, gapped bands silently fall through to
        # CRITICAL, and an unknown/non-string category breaks the UI.
        categories = {"EXCELLENT", "GOOD", "NEEDS_ATTENTION", "POOR",
                      "CRITICAL"}
        if not v:
            raise ValueError("bands required")
        seen = set()
        for band in v:
            if not isinstance(band, dict) or set(band) != {"min", "max",
                                                           "category"}:
                raise ValueError("each band needs exactly min, max, category")
            if (not isinstance(band["category"], str)
                    or band["category"] not in categories
                    or band["category"] in seen):
                raise ValueError(
                    "band categories must be unique and one of "
                    f"{sorted(categories)}")
            seen.add(band["category"])
            for bound in (band["min"], band["max"]):
                if (isinstance(bound, bool)
                        or not isinstance(bound, (int, float))
                        or not math.isfinite(bound)):
                    raise ValueError("band bounds must be finite numbers")
            if not (0 <= band["min"] <= band["max"] <= 100):
                raise ValueError("band range must be within 0..100")
        ordered = sorted(v, key=lambda b: b["min"])
        if ordered[0]["min"] != 0 or ordered[-1]["max"] != 100:
            raise ValueError("bands must cover 0..100")
        for prev, nxt in zip(ordered, ordered[1:]):
            # Contiguous, allowing the DEMO 89.999 -> 90 style step
            # (scores are rounded to 2dp, so a <=0.001 step has no
            # reachable score inside it) and a shared boundary point.
            if not (0 <= nxt["min"] - prev["max"] <= 0.0011):
                raise ValueError(
                    "bands must be contiguous with no overlaps or gaps")
        return v


def _validate_timezone(v):
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
    try:
        ZoneInfo(v)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError("unknown timezone")
    return v


class ShiftCreate(RequestModel):
    area_id: uuid.UUID
    # Stripped + non-blank like master-data identity strings: a
    # whitespace-only shift name passed min_length and stored blank.
    name: Annotated[str, StringConstraints(
        strip_whitespace=True, min_length=1, max_length=64)]
    start_time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    end_time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    timezone: str = Field(default="Asia/Kolkata", max_length=64)

    @field_validator("timezone")
    @classmethod
    def _check_tz(cls, v):
        return _validate_timezone(v)

    @model_validator(mode="after")
    def _check_not_zero_length(self):
        # start == end silently became a 24-hour shift period in
        # shift_period (end <= start rolls to next day) — a typo'd
        # end_time would aggregate a full day into one handover.
        if self.start_time == self.end_time:
            raise ValueError("shift end_time must differ from start_time")
        return self


class ShiftPatch(RequestModel):
    name: Annotated[str, StringConstraints(
        strip_whitespace=True, min_length=1, max_length=64)] | None = None
    start_time: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    end_time: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    timezone: str | None = Field(default=None, max_length=64)
    is_active: bool | None = None

    @field_validator("timezone")
    @classmethod
    def _check_tz(cls, v):
        # Same validation as create: an invalid timezone stored here would
        # crash every later handover generation for the shift.
        return _validate_timezone(v) if v is not None else v


class HandoverGenerateRequest(RequestModel):
    shift_id: uuid.UUID
    # Local date (shift timezone) the shift instance starts on; defaults to
    # the most recently completed instance.
    shift_date: date | None = None


class HandoverAckRequest(RequestModel):
    ack_role: str = Field(pattern=r"^(OUTGOING|INCOMING)$")
    remarks: str | None = Field(default=None, max_length=2000)
