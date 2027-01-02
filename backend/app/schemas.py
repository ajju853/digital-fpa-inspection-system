"""Pydantic request/response schemas — every route declares response_model
(contract tests enforce this, docs/API-CONTRACT-AND-PERFORMANCE.md)."""
import uuid
from datetime import date, datetime, timezone
from typing import Annotated, Any, ClassVar

from pydantic import (BaseModel, ConfigDict, Field, PlainSerializer,
                      StringConstraints, WithJsonSchema, field_validator,
                      model_validator)


def utc_iso(value: datetime | None) -> str | None:
    """ISO-8601 UTC with ``Z`` suffix (design §1.4, GAP-C5).

    DB timestamps are stored as UTC; SQLite returns them naive, so a
    naive value is interpreted as UTC (never local time). Aware values
    are converted to UTC.
    """
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def as_utc(value: datetime | None) -> datetime | None:
    """Normalize a client-supplied datetime to aware UTC for DB compares.

    Clients may send ``Z``, an explicit offset (the web register/audit
    IST day bounds send ``+05:30``), or naive (assumed UTC). This must
    happen before the value reaches SQLAlchemy: on SQLite an aware
    non-UTC datetime is stored/compared with its offset stripped and
    NO conversion, so ``2026-12-27T00:00:00+05:30`` would compare as
    midnight UTC instead of 18:30 UTC the day before — silently
    selecting the wrong IST day. Aware UTC compares correctly on both
    SQLite (naive-UTC storage) and Postgres (timestamptz).
    """
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


# Response timestamp type: serializes to "...Z" in JSON mode while the
# Python value stays a datetime. Request models keep plain ``datetime``
# so clients may send Z, an explicit offset, or naive (assumed UTC).
UtcDateTime = Annotated[
    datetime,
    PlainSerializer(utc_iso, return_type=str, when_used="json"),
    WithJsonSchema({"type": "string", "format": "date-time"}),
]


class RequestModel(BaseModel):
    """Base for every request body model (design §1.1, GAP-C3).

    Unknown fields are rejected with 422 instead of silently ignored,
    so client typos fail loudly. Free-form payloads stay free-form
    *inside* their declared dict fields (rule_set, config, parameters,
    setting value). Fields a current client legitimately round-trips
    are declared explicitly on the model (see BarcodeItem).
    """

    model_config = ConfigDict(extra="forbid")

    # PATCH-style fields typed ``X | None = None`` mean "omitted =
    # unchanged"; an explicit JSON null for a non-nullable column
    # must be a 422, never a stored NULL / 500 / silent no-op.
    # Subclasses list those fields here.
    _non_nullable_fields: ClassVar[frozenset] = frozenset()

    @model_validator(mode="before")
    @classmethod
    def _reject_explicit_nulls(cls, data):
        if isinstance(data, dict):
            bad = sorted(f for f in cls._non_nullable_fields
                         if f in data and data[f] is None)
            if bad:
                raise ValueError(
                    f"{', '.join(bad)} must not be null")
        return data

# Optimistic-lock token: a real JSON integer only. Pydantic lax mode
# coerced "3" and 3.0 to 3 (and True to 1), so a client bug that
# stringifies the version silently passed the lock check instead of
# failing loudly like containment's StrictVersion already does.
StrictVersion = Annotated[int, Field(strict=True, ge=1)]


class ErrorBody(BaseModel):
    code: str
    message: str
    details: dict[str, Any] = {}
    request_id: str


class ErrorResponse(BaseModel):
    error: ErrorBody


# ---- Auth / users ----
class LoginRequest(RequestModel):
    # SEC-FPA-025: bounded inputs — an unbounded password feeds Argon2
    # (CPU/memory DoS) and an unbounded username bloats limiter keys.
    # Stripped like user creation strips it: " admin " (mobile keyboard
    # autocorrect/space) must log in as "admin", not 401.
    username: Annotated[str, StringConstraints(
        strip_whitespace=True, min_length=1, max_length=64)]
    password: str = Field(min_length=1, max_length=128)
    device_id: str | None = Field(default=None, max_length=128)


class UserOut(BaseModel):
    id: uuid.UUID
    username: str
    full_name: str
    email: str | None = None
    employee_id: str | None = None
    is_active: bool
    must_change_password: bool
    roles: list[str] = []
    permissions: list[str] = []


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    refresh_token: str = Field(min_length=1, max_length=512)
    user: UserOut


class RefreshRequest(RequestModel):
    refresh_token: str = Field(min_length=1, max_length=512)


class ForgotPasswordRequest(RequestModel):
    email: str = Field(min_length=3, max_length=255)


def _validate_new_password(value: str) -> str:
    # SEC-FPA-005: min 12 + denylist for user-chosen passwords.
    from .security import password_policy_error
    error = password_policy_error(value)
    if error:
        raise ValueError(f"new_password {error}")
    return value


class ResetPasswordRequest(RequestModel):
    token: str = Field(min_length=10, max_length=512)
    new_password: str = Field(min_length=12, max_length=128)

    @field_validator("new_password")
    @classmethod
    def _policy(cls, value):
        return _validate_new_password(value)


class ChangePasswordRequest(RequestModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=12, max_length=128)

    @field_validator("new_password")
    @classmethod
    def _policy(cls, value):
        return _validate_new_password(value)


def _validate_user_email(value: str | None) -> str | None:
    """Normalize an optional user email; blank means "no email".

    Previously any string was stored verbatim ("not-an-email", ""),
    which silently breaks password-reset delivery for that account
    and makes the case-insensitive forgot-password lookup match a
    mailbox nobody owns. Blank normalizes to None (the web form sends
    ``trim() || null``; API clients sending "" get the same result
    instead of a stored empty string that then collides as a
    "duplicate email" for the next blank)."""
    if value is None:
        return None
    value = value.strip().lower()
    if not value:
        return None
    import re
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value):
        raise ValueError("must be a valid email address")
    return value


def _blank_to_none(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


class UserCreate(RequestModel):
    # Stripped before length checks: "   " previously passed min_length
    # and was stored as username "" (an account that can never log
    # in); a blank full_name rendered as an empty actor everywhere.
    username: Annotated[str, StringConstraints(
        strip_whitespace=True, min_length=3, max_length=64)]
    full_name: Annotated[str, StringConstraints(
        strip_whitespace=True, min_length=1, max_length=128)]
    # Admin-set temporary password: min 12 (SEC-FPA-005); denylist is
    # enforced when the user replaces it (must_change_password=True).
    password: str = Field(min_length=12, max_length=128)
    email: str | None = Field(default=None, max_length=255)
    employee_id: str | None = Field(default=None, max_length=32)
    roles: list[str] = Field(default=["INSPECTOR"], max_length=10)

    @field_validator("email")
    @classmethod
    def _email(cls, value):
        return _validate_user_email(value)

    @field_validator("employee_id")
    @classmethod
    def _employee_id(cls, value):
        return _blank_to_none(value)


class UserPatch(RequestModel):
    _non_nullable_fields = frozenset({"full_name", "is_active"})
    full_name: Annotated[str, StringConstraints(
        strip_whitespace=True, min_length=1, max_length=128)] | None = None
    email: str | None = Field(default=None, max_length=255)
    employee_id: str | None = Field(default=None, max_length=32)
    is_active: bool | None = None

    @field_validator("email")
    @classmethod
    def _email(cls, value):
        return _validate_user_email(value)

    @field_validator("employee_id")
    @classmethod
    def _employee_id(cls, value):
        return _blank_to_none(value)


class RolesAssign(RequestModel):
    roles: list[str] = Field(max_length=10)


class RoleOut(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    permissions: list[str] = []


class PermissionOut(BaseModel):
    id: uuid.UUID
    code: str
    description: str | None = None


class PageOut(BaseModel):
    data: list[Any]
    total: int
    page: int
    page_size: int


class CursorPageOut(BaseModel):
    data: list[Any]
    next_cursor: str | None = None
    has_more: bool
    # Present only when page/page_size mode was requested
    # (docs/API-PAGINATION.md); cursor mode leaves them null.
    total: int | None = None
    page: int | None = None
    page_size: int | None = None


# Master-data identity strings: stripped, non-blank, and bounded by the
# DB column width (models.py) so empty/whitespace/overlong values are a
# 422 here, never a stored blank or a PostgreSQL truncation 500.
def _bounded_str(max_length: int):
    return Annotated[str, StringConstraints(
        strip_whitespace=True, min_length=1, max_length=max_length)]


_Str32 = _bounded_str(32)    # machines.code, part_revisions.revision_code
_Str64 = _bounded_str(64)    # parts.part_number, inspection_templates.code
_Str128 = _bounded_str(128)  # machines.name
_Str255 = _bounded_str(255)  # parts.name, inspection_templates.name
_MachineCode = Annotated[str, StringConstraints(
    strip_whitespace=True, min_length=1, max_length=32,
    pattern=r"^[A-Za-z0-9][A-Za-z0-9._/-]*$")]


# ---- Master data ----
class AreaOut(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    is_active: bool
    sort_order: int
    machine_count: int = 0


class MachineOut(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    description: str | None = None
    is_active: bool
    version: int
    area: AreaOut | None = None
    area_name: str | None = None
    message: str | None = None  # set on soft-delete response
    qr_payload: str | None = None
    # Id of the ACTIVE MachineQrCode row (GAP-C2): the identifier
    # POST /machines/{id}/qr-codes/{qr_id}/revoke expects. Present
    # exactly when qr_payload is present; null when no QR is active
    # (or the serializer did not load QR state, e.g. QR-validate).
    qr_id: uuid.UUID | None = None


class MachineCreate(RequestModel):
    area_id: uuid.UUID
    code: _MachineCode
    name: _Str128
    description: str | None = None


class MachinePatch(RequestModel):
    _non_nullable_fields = frozenset({"name", "is_active", "area_id"})
    name: _Str128 | None = None
    description: str | None = None
    is_active: bool | None = None
    area_id: uuid.UUID | None = None


class QrValidateRequest(RequestModel):
    qr_payload: str = Field(min_length=1, max_length=512)


class QrValidateResponse(BaseModel):
    machine: MachineOut
    applicable_template: dict[str, Any] | None = None
    last_inspection: dict[str, Any] | None = None


class PartOut(BaseModel):
    id: uuid.UUID
    part_number: str
    name: str
    description: str | None = None
    is_active: bool
    version: int
    revisions: list[dict[str, Any]] = []


class PartCreate(RequestModel):
    part_number: _Str64
    name: _Str255
    description: str | None = None
    revision_code: _Str32 = "A"


class PartPatch(RequestModel):
    _non_nullable_fields = frozenset({"name", "is_active"})
    name: _Str255 | None = None
    description: str | None = None
    is_active: bool | None = None


class RevisionCreate(RequestModel):
    revision_code: _Str32
    make_current: bool = True
    notes: str | None = None
    effective_from: date | None = None


# ---- Templates / checkpoints / grades ----
class CheckpointVersionOut(BaseModel):
    id: uuid.UUID
    checkpoint_id: uuid.UUID
    code: str
    label: str
    instruction: str | None = None
    acceptance_criteria: str | None = None
    result_type: str
    is_required: bool
    is_enabled: bool
    sort_order: int
    numeric_min: float | None = None
    numeric_max: float | None = None
    unit: str | None = None
    select_options: list | None = None
    ng_values: list | None = None
    photo_required: bool
    config: dict = {}


class TemplateVersionOut(BaseModel):
    id: uuid.UUID
    template_id: uuid.UUID
    version_number: int
    status: str
    rule_set: dict
    rule_set_version: int
    change_note: str | None = None
    published_by: uuid.UUID | None = None
    published_at: UtcDateTime | None = None
    checkpoints: list[CheckpointVersionOut] = []


class TemplateOut(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    description: str | None = None
    area_id: uuid.UUID | None = None
    part_id: uuid.UUID | None = None
    is_active: bool
    published_version: TemplateVersionOut | None = None


class TemplateCreate(RequestModel):
    code: _Str64
    name: _Str255
    description: str | None = None
    area_id: uuid.UUID | None = None
    part_id: uuid.UUID | None = None


class TemplateVersionPatch(RequestModel):
    _non_nullable_fields = frozenset({"rule_set"})
    rule_set: dict | None = None
    change_note: str | None = Field(default=None, max_length=1000)


class CheckpointBulkItem(RequestModel):
    _non_nullable_fields = frozenset({
        "checkpoint_id", "label", "result_type", "is_required",
        "is_enabled", "sort_order", "photo_required", "config"})
    checkpoint_id: uuid.UUID
    # DB widths: label String(255), unit String(32); numeric bounds
    # are Numeric(14,4) — inf/nan/overflow are 422, never a 500.
    label: _Str255
    instruction: str | None = Field(default=None, max_length=4000)
    acceptance_criteria: str | None = Field(
        default=None, max_length=4000)
    result_type: str = Field(
        default="PASS_FAIL",
        pattern="^(PASS_FAIL|NUMERIC|TEXT|SELECT|GRADE)$")
    is_required: bool = True
    is_enabled: bool = False
    sort_order: int = Field(ge=0, le=100_000)
    numeric_min: float | None = Field(
        default=None, allow_inf_nan=False)
    numeric_max: float | None = Field(
        default=None, allow_inf_nan=False)
    unit: str | None = Field(default=None, max_length=32)
    select_options: list | None = Field(default=None, max_length=100)
    ng_values: list | None = Field(default=None, max_length=100)
    photo_required: bool = False
    config: dict = {}

    @model_validator(mode="after")
    def _numeric_bounds(self):
        for name in ("numeric_min", "numeric_max"):
            value = getattr(self, name)
            if value is not None and abs(value) >= 10_000_000_000:
                raise ValueError(
                    f"{name} exceeds the measurable range "
                    "(max 9999999999.9999)")
        if (self.numeric_min is not None
                and self.numeric_max is not None
                and self.numeric_min > self.numeric_max):
            raise ValueError("numeric_min must not exceed numeric_max")
        return self


class CheckpointBulkRequest(RequestModel):
    checkpoints: list[CheckpointBulkItem] = Field(max_length=100)


class GradeOut(BaseModel):
    id: uuid.UUID
    code: str
    label: str
    description: str | None = None
    sort_order: int
    is_active: bool
    reference_photos: list[dict[str, Any]] = []


class GradePatch(RequestModel):
    _non_nullable_fields = frozenset({"label", "is_active"})
    # surface_grades.label is String(64).
    label: _Str64 | None = None
    description: str | None = Field(default=None, max_length=4000)
    is_active: bool | None = None


# ---- Inspections ----
def _validate_client_timestamp(value):
    """SEC-FPA-035: client-supplied timestamps (client_created_at /
    captured_at / scanned_at) are evidence metadata, never trusted
    blindly: normalize to UTC (an aware non-UTC value stored raw on
    SQLite loses its offset unconverted) and reject absurd values —
    more than 24h in the future (device clock skew allowance) or more
    than 90 days in the past (offline drafts sync within days; older
    is backdated evidence, not a late sync)."""
    if value is None:
        return None
    from datetime import timedelta
    normalized = as_utc(value)
    now = datetime.now(timezone.utc)
    if normalized > now + timedelta(hours=24):
        raise ValueError("timestamp is more than 24h in the future")
    if normalized < now - timedelta(days=90):
        raise ValueError("timestamp is more than 90 days in the past")
    return normalized


class InspectionCreate(RequestModel):
    id: uuid.UUID | None = None
    machine_id: uuid.UUID
    part_revision_id: uuid.UUID
    # batch_lot / device_id are String(128) in the DB: overlong is a
    # 422 here, never a PostgreSQL truncation 500 at insert (SQLite
    # silently stored 200-char values).
    batch_lot: str | None = Field(default=None, max_length=128)
    # SQM-2: active material lot (scan/pick internal_lot_code);
    # unapproved/expired/wrong-part lot -> 409, audited.
    material_batch_id: uuid.UUID | None = None
    client_created_at: datetime | None = None
    device_id: str | None = Field(default=None, max_length=128)

    @field_validator("client_created_at")
    @classmethod
    def _client_created_at_window(cls, value):
        return _validate_client_timestamp(value)


class InspectionPatch(RequestModel):
    _non_nullable_fields = frozenset({"expected_version"})
    # Presence is significant (model_fields_set, FPA-QA-006): an explicit
    # null clears the field on a DRAFT; omitting it leaves it unchanged.
    batch_lot: str | None = Field(default=None, max_length=128)
    material_batch_id: uuid.UUID | None = None
    surface_grade_id: uuid.UUID | None = None
    # Bounded like every other free-text note (web remarks cap at
    # 2000): an unbounded note was echoed in every detail payload.
    grade_note: str | None = Field(default=None, max_length=2000)
    # SEC-FPA-003: required by the handler before any mutation —
    # omitting it used to bypass optimistic locking entirely (stale
    # overwrite). Kept optional in the schema so state/ownership/
    # field-validation errors keep their precedence; mobile always
    # sends the version it loaded, web does not call these routes.
    expected_version: StrictVersion | None = None


class CheckpointResultItem(RequestModel):
    checkpoint_id: uuid.UUID
    # OK/NG or a short select value in every client; 255 is generous
    # headroom, not a factory limit. Unbounded, a 200KB value was
    # stored and echoed in every detail/list payload.
    result_value: str | None = Field(default=None, max_length=255)
    numeric_value: float | None = Field(default=None, allow_inf_nan=False)
    # Matches the web remark inputs' maxLength=2000; a voice-transcript
    # remark longer than this now 422s instead of bloating payloads.
    remark: str | None = Field(default=None, max_length=2000)
    # Gauge Calibration Tracker: gauge used for this measurement, by id
    # (selected) or code/serial (scanned). Presence in the payload is
    # significant (model_fields_set): sending null explicitly clears a
    # draft gauge selection; omitting the fields keeps the existing one.
    # The backend validates active + calibration validity before
    # accepting the measurement — there is no bypass field.
    gauge_id: uuid.UUID | None = None
    gauge_code: str | None = None
    # gauge_usages.measurement_unit is String(32): bound it here so an
    # overlong unit is a 422, not a PostgreSQL truncation 500.
    measurement_unit: str | None = Field(default=None, max_length=32)

    @field_validator("numeric_value", mode="before")
    @classmethod
    def _numeric_is_number(cls, value):
        # A measurement is a JSON number: True coerced to 1.0 and
        # "5.5" to 5.5 in lax mode, silently recording a value the
        # inspector never entered.
        if isinstance(value, (bool, str)):
            raise ValueError("numeric_value must be a number")
        return value

    @field_validator("numeric_value")
    @classmethod
    def _numeric_within_column(cls, value):
        # inspection_checkpoints.numeric_value is Numeric(14, 4):
        # |value| must stay below 10^10 or PostgreSQL raises a numeric
        # field overflow 500 at insert (SQLite stored 1e20 happily).
        if value is not None and abs(value) >= 10_000_000_000:
            raise ValueError(
                "numeric_value exceeds the measurable range "
                "(max 9999999999.9999)")
        return value


class CheckpointResultsRequest(RequestModel):
    _non_nullable_fields = frozenset({"expected_version", "results"})
    results: list[CheckpointResultItem] = Field(max_length=100)
    expected_version: StrictVersion | None = None  # SEC-FPA-003: handler-required


class BarcodeItem(RequestModel):
    _non_nullable_fields = frozenset({"barcode_type", "scan_source"})
    barcode_type: str = Field(min_length=1, max_length=32)
    # Explicit null = delete this barcode type from the DRAFT
    # (FPA-QA-006 clear propagation). Omitting the type entirely from
    # the PUT leaves any existing row unchanged (partial clients).
    value: str | None = None
    scan_source: str = "SCAN"
    manual_reason: str | None = Field(default=None, max_length=500)
    scanned_at: datetime | None = None
    # Accepted for client round-trip compatibility only; ignored —
    # validation_status is always recomputed server-side.
    validation_status: str | None = None

    @field_validator("scan_source", mode="before")
    @classmethod
    def _normalize_scan_source(cls, value):
        # DB enum is SCAN/MANUAL. Older mobile builds send "CAMERA" for a
        # camera scan — normalize it instead of 500ing (QA-11). Anything
        # else is rejected here (422) so an invalid enum can never be
        # committed and poison later loads of the inspection.
        if value is None:
            return "SCAN"
        normalized = str(value).strip().upper()
        if normalized == "CAMERA":
            return "SCAN"
        if normalized not in ("SCAN", "MANUAL"):
            raise ValueError("scan_source must be SCAN or MANUAL")
        return normalized

    @field_validator("scanned_at")
    @classmethod
    def _scanned_at_window(cls, value):
        return _validate_client_timestamp(value)


class BarcodesRequest(RequestModel):
    _non_nullable_fields = frozenset({"expected_version", "barcodes"})
    barcodes: list[BarcodeItem] = Field(max_length=20)
    expected_version: StrictVersion | None = None  # SEC-FPA-003: handler-required


class SubmitRequest(RequestModel):
    _non_nullable_fields = frozenset({"expected_version"})
    expected_version: StrictVersion | None = None  # SEC-FPA-003: handler-required


class InspectionOut(BaseModel):
    id: uuid.UUID
    inspection_number: str | None = None
    status: str
    version: int
    revision_number: int
    machine_id: uuid.UUID
    area_id: uuid.UUID
    part_revision_id: uuid.UUID
    template_version_id: uuid.UUID
    inspector_id: uuid.UUID
    surface_grade_id: uuid.UUID | None = None
    grade_note: str | None = None
    batch_lot: str | None = None
    material_batch_id: uuid.UUID | None = None
    internal_lot_code: str | None = None
    status_reasons: list = []
    # Module 2 ILUO skill-gate stamp (WARN / override), else null.
    skill_warning: dict | None = None
    submitted_at: UtcDateTime | None = None
    # Phase 1: FPA validity stamp (on approval) + inspection kind.
    valid_until: UtcDateTime | None = None
    inspection_kind: str = "FPA"
    closed_at: UtcDateTime | None = None
    created_at: UtcDateTime
    updated_at: UtcDateTime
    machine: dict[str, Any] | None = None
    part: dict[str, Any] | None = None
    inspector: dict[str, Any] | None = None
    # Flat convenience labels (QA-06): mobile list/detail screens read
    # these directly; nested objects above remain the canonical shape.
    machine_name: str | None = None
    inspector_name: str | None = None
    area_name: str | None = None
    # Additive (API audit B): grade code/label + real nested counts,
    # present in list/queue mode too where the arrays below are [].
    surface_grade: dict[str, Any] | None = None
    grade_code: str | None = None
    grade_label: str | None = None
    checkpoint_count: int = 0
    barcode_count: int = 0
    photo_count: int = 0
    review_count: int = 0
    checkpoints: list[dict[str, Any]] = []
    gauge_usages: list[dict[str, Any]] = []
    barcodes: list[dict[str, Any]] = []
    photos: list[dict[str, Any]] = []
    reviews: list[dict[str, Any]] = []


class SubmitResponse(BaseModel):
    id: uuid.UUID
    inspection_number: str | None
    status: str
    status_reasons: list
    submitted_at: UtcDateTime | None
    version: int


class ReviewRequest(RequestModel):
    # Optional at schema level: the dedicated /close endpoint forces
    # CLOSE, so clients need not send a redundant action there. The
    # /reviews handler still rejects a missing/unknown action (422).
    # reason_code is String(64) in the DB: overlong is a 422 here, not
    # a PostgreSQL truncation 500 at insert.
    action: str = Field(default="", max_length=32)
    reason_code: str | None = Field(default=None, max_length=64)
    comment: str | None = Field(default=None, max_length=4000)
    # SEC-FPA-020: optional for current web/mobile review clients
    # (neither sends it); enforced when present. The backend atomic
    # claim on (status, version) applies regardless.
    expected_version: StrictVersion | None = None


class ReviewResponse(BaseModel):
    inspection_id: uuid.UUID
    from_status: str
    to_status: str
    review_id: uuid.UUID
    revision_inspection_id: uuid.UUID | None = None


class PhotoCreateRequest(RequestModel):
    id: uuid.UUID | None = None
    checkpoint_id: uuid.UUID | None = None
    photo_type: str = "CHECKPOINT"
    content_type: str = "image/jpeg"
    # inspection_photos.caption is String(255): overlong captions are a
    # 422 here, not a PostgreSQL truncation 500 at insert.
    caption: str | None = Field(default=None, max_length=255)
    captured_at: datetime | None = None

    @field_validator("captured_at")
    @classmethod
    def _captured_at_window(cls, value):
        return _validate_client_timestamp(value)


class PhotoOut(BaseModel):
    id: uuid.UUID
    inspection_id: uuid.UUID
    checkpoint_id: uuid.UUID | None = None
    photo_type: str
    content_type: str
    size_bytes: int
    sha256: str | None = None
    upload_status: str
    caption: str | None = None
    upload_url: str | None = None
    created_at: UtcDateTime


class DownloadUrlOut(BaseModel):
    url: str
    expires_in_seconds: int = 900


# ---- Notifications / reports / dashboard / misc ----
class NotificationOut(BaseModel):
    id: uuid.UUID
    type: str
    title: str
    body: str
    entity_type: str | None = None
    entity_id: uuid.UUID | None = None
    is_read: bool
    created_at: UtcDateTime


class UnreadCountOut(BaseModel):
    unread_count: int


class PushTokenRequest(RequestModel):
    device_id: Annotated[str, StringConstraints(
        strip_whitespace=True, min_length=1, max_length=128)]
    push_token: Annotated[str, StringConstraints(
        strip_whitespace=True, min_length=8, max_length=512)]
    platform: str | None = Field(default=None, max_length=16)


class PushTokenUnregisterRequest(RequestModel):
    device_id: Annotated[str, StringConstraints(
        strip_whitespace=True, min_length=1, max_length=128)]


class ReportExportRequest(RequestModel):
    report_code: str
    format: str = "EXCEL"
    parameters: dict[str, Any] = {}


class ReportExportOut(BaseModel):
    id: uuid.UUID
    report_code: str
    format: str
    parameters: dict
    status: str
    size_bytes: int | None = None
    row_count: int | None = None
    error_message: str | None = None
    created_at: UtcDateTime


class DashboardSummaryOut(BaseModel):
    total: int
    by_status: dict[str, int]
    approval_rate: float | None
    # PRD first-pass: approved without review / submitted (see
    # routers_platform.dashboard_summary). Counts ride along so the
    # UI can label the denominator instead of guessing it.
    first_pass_rate: float | None = None
    first_pass_approved: int = 0
    submitted_count: int = 0
    ok_vs_ng: dict[str, int]
    by_area: list[dict[str, Any]]
    by_machine: list[dict[str, Any]]
    by_inspector: list[dict[str, Any]]
    trend: list[dict[str, Any]]
    recent: list[dict[str, Any]]


class AuditLogOut(BaseModel):
    id: uuid.UUID
    actor_id: uuid.UUID | None = None
    actor_role: str | None = None
    actor_name: str | None = None
    actor_username: str | None = None
    action: str
    entity_type: str
    entity_id: uuid.UUID | None = None
    before: dict | None = None
    after: dict | None = None
    created_at: UtcDateTime


class AuditChainVerifyOut(BaseModel):
    ok: bool
    checked: int
    head_hash: str | None = None
    first_broken: dict | None = None
    verified_at: str


class SettingOut(BaseModel):
    key: str
    value: Any
    value_type: str
    description: str | None = None


class SettingPatch(RequestModel):
    value: Any


class SyncSessionRequest(RequestModel):
    # Bounded to the DeviceSyncRecord columns (device_id String(128),
    # app_version String(32), platform String(16), counters Integer):
    # overlong/overflow values are a client 422, never a PostgreSQL
    # truncation/overflow 500 (SQLite silently accepted them).
    device_id: Annotated[str, StringConstraints(
        strip_whitespace=True, min_length=1, max_length=128)] | None = None
    # Legacy mobile builds sent {device, pending} (QA-04); accept the alias
    # so sync sessions from old builds are still recorded. `pending` is a
    # queue depth, not applied operations, so it is accepted but not
    # misrecorded as operations_applied.
    device: Annotated[str, StringConstraints(
        strip_whitespace=True, min_length=1, max_length=128)] | None = None
    pending: int | None = Field(default=None, ge=0, le=2_147_483_647)
    app_version: str | None = Field(default=None, max_length=32)
    platform: str | None = Field(default=None, max_length=16)
    operations_applied: int = Field(default=0, ge=0, le=2_147_483_647)
    operations_failed: int = Field(default=0, ge=0, le=2_147_483_647)
    conflicts: int = Field(default=0, ge=0, le=2_147_483_647)

    @model_validator(mode="after")
    def _require_device_id(self):
        if not self.device_id:
            self.device_id = self.device
        if not self.device_id:
            raise ValueError("device_id is required")
        return self


class HealthOut(BaseModel):
    status: str
    service: str
    version: str


class MessageOut(BaseModel):
    message: str
