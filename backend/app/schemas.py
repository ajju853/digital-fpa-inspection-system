"""Pydantic request/response schemas — every route declares response_model
(contract tests enforce this, docs/API-CONTRACT-AND-PERFORMANCE.md)."""
import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class ErrorBody(BaseModel):
    code: str
    message: str
    details: dict[str, Any] = {}
    request_id: str


class ErrorResponse(BaseModel):
    error: ErrorBody


# ---- Auth / users ----
class LoginRequest(BaseModel):
    username: str
    password: str
    device_id: str | None = None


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
    refresh_token: str
    user: UserOut


class RefreshRequest(BaseModel):
    refresh_token: str


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8)


class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    full_name: str
    password: str = Field(min_length=8)
    email: str | None = None
    employee_id: str | None = None
    roles: list[str] = ["INSPECTOR"]


class UserPatch(BaseModel):
    full_name: str | None = None
    email: str | None = None
    employee_id: str | None = None
    is_active: bool | None = None


class RolesAssign(BaseModel):
    roles: list[str]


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
    qr_payload: str | None = None


class MachineCreate(BaseModel):
    area_id: uuid.UUID
    code: str = Field(max_length=32)
    name: str
    description: str | None = None


class MachinePatch(BaseModel):
    name: str | None = None
    description: str | None = None
    is_active: bool | None = None
    area_id: uuid.UUID | None = None


class QrValidateRequest(BaseModel):
    qr_payload: str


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


class PartCreate(BaseModel):
    part_number: str
    name: str
    description: str | None = None
    revision_code: str = "A"


class PartPatch(BaseModel):
    name: str | None = None
    description: str | None = None
    is_active: bool | None = None


class RevisionCreate(BaseModel):
    revision_code: str
    make_current: bool = True
    notes: str | None = None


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


class TemplateCreate(BaseModel):
    code: str
    name: str
    description: str | None = None
    area_id: uuid.UUID | None = None
    part_id: uuid.UUID | None = None


class TemplateVersionPatch(BaseModel):
    rule_set: dict | None = None
    change_note: str | None = None


class CheckpointBulkItem(BaseModel):
    checkpoint_id: uuid.UUID
    label: str
    instruction: str | None = None
    acceptance_criteria: str | None = None
    result_type: str = "PASS_FAIL"
    is_required: bool = True
    is_enabled: bool = False
    sort_order: int
    numeric_min: float | None = None
    numeric_max: float | None = None
    unit: str | None = None
    select_options: list | None = None
    ng_values: list | None = None
    photo_required: bool = False
    config: dict = {}


class CheckpointBulkRequest(BaseModel):
    checkpoints: list[CheckpointBulkItem]


class GradeOut(BaseModel):
    id: uuid.UUID
    code: str
    label: str
    description: str | None = None
    sort_order: int
    is_active: bool
    reference_photos: list[dict[str, Any]] = []


class GradePatch(BaseModel):
    label: str | None = None
    description: str | None = None
    is_active: bool | None = None


# ---- Inspections ----
class InspectionCreate(BaseModel):
    id: uuid.UUID | None = None
    machine_id: uuid.UUID
    part_revision_id: uuid.UUID
    batch_lot: str | None = None
    client_created_at: datetime | None = None
    device_id: str | None = None


class InspectionPatch(BaseModel):
    batch_lot: str | None = None
    surface_grade_id: uuid.UUID | None = None
    grade_note: str | None = None
    expected_version: int | None = None


class CheckpointResultItem(BaseModel):
    checkpoint_id: uuid.UUID
    result_value: str | None = None
    numeric_value: float | None = None
    remark: str | None = None


class CheckpointResultsRequest(BaseModel):
    results: list[CheckpointResultItem]
    expected_version: int | None = None


class BarcodeItem(BaseModel):
    barcode_type: str
    value: str
    scan_source: str = "SCAN"
    manual_reason: str | None = None
    scanned_at: datetime | None = None


class BarcodesRequest(BaseModel):
    barcodes: list[BarcodeItem]
    expected_version: int | None = None


class SubmitRequest(BaseModel):
    expected_version: int | None = None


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
    status_reasons: list = []
    submitted_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    machine: dict[str, Any] | None = None
    part: dict[str, Any] | None = None
    inspector: dict[str, Any] | None = None
    checkpoints: list[dict[str, Any]] = []
    barcodes: list[dict[str, Any]] = []
    photos: list[dict[str, Any]] = []
    reviews: list[dict[str, Any]] = []


class SubmitResponse(BaseModel):
    id: uuid.UUID
    inspection_number: str | None
    status: str
    status_reasons: list
    submitted_at: datetime | None
    version: int


class ReviewRequest(BaseModel):
    action: str
    reason_code: str | None = None
    comment: str | None = None


class ReviewResponse(BaseModel):
    inspection_id: uuid.UUID
    from_status: str
    to_status: str
    review_id: uuid.UUID
    revision_inspection_id: uuid.UUID | None = None


class PhotoCreateRequest(BaseModel):
    id: uuid.UUID | None = None
    checkpoint_id: uuid.UUID | None = None
    photo_type: str = "CHECKPOINT"
    content_type: str = "image/jpeg"
    caption: str | None = None
    captured_at: datetime | None = None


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
    created_at: datetime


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
    created_at: datetime


class UnreadCountOut(BaseModel):
    unread_count: int


class PushTokenRequest(BaseModel):
    device_id: str
    push_token: str
    platform: str | None = None


class ReportExportRequest(BaseModel):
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
    created_at: datetime


class DashboardSummaryOut(BaseModel):
    total: int
    by_status: dict[str, int]
    approval_rate: float | None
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
    action: str
    entity_type: str
    entity_id: uuid.UUID | None = None
    before: dict | None = None
    after: dict | None = None
    created_at: datetime


class SettingOut(BaseModel):
    key: str
    value: Any
    value_type: str
    description: str | None = None


class SettingPatch(BaseModel):
    value: Any


class SyncSessionRequest(BaseModel):
    device_id: str
    app_version: str | None = None
    platform: str | None = None
    operations_applied: int = 0
    operations_failed: int = 0
    conflicts: int = 0


class HealthOut(BaseModel):
    status: str
    service: str
    version: str


class MessageOut(BaseModel):
    message: str
