"""SQLAlchemy models — LLD §4 schema. Postgres-compatible portable types;
SQLite used only for local tests."""
import uuid
from datetime import datetime, timezone

from sqlalchemy import (JSON, BigInteger, Boolean, CheckConstraint, Date,
                        DateTime, Enum, Float, ForeignKey, Index, Integer,
                        Numeric, String, Text, UniqueConstraint, desc)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import Uuid

from .database import Base


def _uuid():
    return uuid.uuid4()


def _now():
    return datetime.now(timezone.utc)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


# ---------------- Identity & access ----------------
class User(Base, TimestampMixin):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    employee_id: Mapped[str | None] = mapped_column(String(32), unique=True, nullable=True)
    full_name: Mapped[str] = mapped_column(String(128), nullable=False)
    email: Mapped[str | None] = mapped_column(String(255), unique=True, nullable=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    failed_login_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    # Access-token revocation counter (FPA-QA-016): minted into every
    # access JWT as `tv`; bumped on password reset/change so all
    # previously issued access tokens are rejected immediately
    # (denylist-equivalent without storing every jti).
    token_version: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    roles: Mapped[list["Role"]] = relationship(secondary="user_roles", back_populates="users",
                                               foreign_keys="[UserRole.user_id, UserRole.role_id]")


class Role(Base, TimestampMixin):
    __tablename__ = "roles"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_system: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    users: Mapped[list[User]] = relationship(secondary="user_roles", back_populates="roles",
                                              foreign_keys="[UserRole.role_id, UserRole.user_id]")
    permissions: Mapped[list["Permission"]] = relationship(secondary="role_permissions", back_populates="roles")


class Permission(Base, TimestampMixin):
    __tablename__ = "permissions"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    roles: Mapped[list[Role]] = relationship(secondary="role_permissions", back_populates="permissions")


class RolePermission(Base):
    __tablename__ = "role_permissions"
    role_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True)
    permission_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("permissions.id", ondelete="CASCADE"), primary_key=True)


class UserRole(Base, TimestampMixin):
    __tablename__ = "user_roles"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    role_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True, index=True)
    assigned_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)


class RefreshToken(Base, TimestampMixin):
    __tablename__ = "refresh_tokens"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    family_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    rotated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    replaced_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("refresh_tokens.id"), nullable=True)
    device_info: Mapped[str | None] = mapped_column(String(255), nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)


class IssuedAccessToken(Base):
    """Registry of issued access-token jtis; revoked_at = denylist.

    Access JWTs are otherwise stateless, so without this a logged-out
    (or password-changed) session's access token stayed valid until
    expiry (FPA-QA-005). Every minted jti is recorded with its
    refresh-token family; logout revokes that family's jtis,
    password change/reset revokes all of the user's, and
    deps.get_current_user rejects a revoked jti. Rows are deleted
    once expired (cleanup on issue/logout/password change), so the
    table only ever holds live-or-recently-revoked tokens. A jti
    absent from the table (minted before this registry existed)
    is not denylisted — it simply expires within its 15 minutes.
    """
    __tablename__ = "issued_access_tokens"
    __table_args__ = (Index("ix_issued_access_user", "user_id"),
                      Index("ix_issued_access_family", "family_id"),
                      Index("ix_issued_access_expires", "expires_at"))
    jti: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    family_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)


class IdempotencyKey(Base, TimestampMixin):
    __tablename__ = "idempotency_keys"
    __table_args__ = (UniqueConstraint("user_id", "key", name="uq_idempotency_user_key"),)
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    key: Mapped[str] = mapped_column(String(128), nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    endpoint: Mapped[str] = mapped_column(String(255), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    response_status: Mapped[int] = mapped_column(Integer, nullable=False)
    response_body: Mapped[dict] = mapped_column(JSON, nullable=False)
    resource_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)


# ---------------- Production master data ----------------
class ProductionArea(Base, TimestampMixin):
    __tablename__ = "production_areas"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class Machine(Base, TimestampMixin):
    __tablename__ = "machines"
    __table_args__ = (Index("ix_machines_area_active", "area_id", "is_active"),)
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    area_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("production_areas.id"), nullable=False)
    code: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    area: Mapped[ProductionArea] = relationship()


class MachineQrCode(Base, TimestampMixin):
    __tablename__ = "machine_qr_codes"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    machine_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("machines.id"), nullable=False, index=True)
    payload_token: Mapped[uuid.UUID] = mapped_column(Uuid, unique=True, index=True, nullable=False, default=_uuid)
    status: Mapped[str] = mapped_column(Enum("ACTIVE", "REVOKED", "REPLACED", name="qr_status"), default="ACTIVE", nullable=False)
    issued_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoke_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    machine: Mapped[Machine] = relationship()


class Part(Base, TimestampMixin):
    __tablename__ = "parts"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    part_number: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    revisions: Mapped[list["PartRevision"]] = relationship(back_populates="part")


class PartRevision(Base, TimestampMixin):
    __tablename__ = "part_revisions"
    __table_args__ = (UniqueConstraint("part_id", "revision_code", name="uq_part_revision_code"),
                      Index("ix_part_rev_current", "part_id", "is_current"))
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    part_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("parts.id"), nullable=False)
    revision_code: Mapped[str] = mapped_column(String(32), nullable=False)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    effective_from: Mapped[datetime | None] = mapped_column(Date, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    part: Mapped[Part] = relationship(back_populates="revisions")


# ---------------- Templates & checkpoints ----------------
class InspectionTemplate(Base, TimestampMixin):
    __tablename__ = "inspection_templates"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    area_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("production_areas.id"), nullable=True)
    part_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("parts.id"), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    versions: Mapped[list["InspectionTemplateVersion"]] = relationship(back_populates="template")


DEFAULT_RULE_SET = {
    "ng_policy": "REVIEW",
    "grade_policy": {"A": "REVIEW", "B": "REVIEW", "C": "REVIEW"},
    "barcode_policy": {"invalid_format": "BLOCK", "duplicate": "REVIEW"},
    "required_photo_policy": "BLOCK",
    "auto_close_approved": False,
    "rules_configured": False,
}


class InspectionTemplateVersion(Base, TimestampMixin):
    __tablename__ = "inspection_template_versions"
    __table_args__ = (UniqueConstraint("template_id", "version_number", name="uq_template_version_number"),
                      Index("ix_template_version_status", "template_id", "status"))
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    template_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("inspection_templates.id"), nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(Enum("DRAFT", "PUBLISHED", "RETIRED", name="template_version_status"),
                                        default="DRAFT", nullable=False)
    rule_set: Mapped[dict] = mapped_column(JSON, default=lambda: dict(DEFAULT_RULE_SET), nullable=False)
    rule_set_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    published_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    change_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    template: Mapped[InspectionTemplate] = relationship(back_populates="versions")
    checkpoint_versions: Mapped[list["CheckpointVersion"]] = relationship(
        back_populates="template_version", order_by="CheckpointVersion.sort_order")


class Checkpoint(Base, TimestampMixin):
    __tablename__ = "checkpoints"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    code: Mapped[str] = mapped_column(String(16), unique=True, index=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class CheckpointVersion(Base, TimestampMixin):
    __tablename__ = "checkpoint_versions"
    __table_args__ = (UniqueConstraint("template_version_id", "checkpoint_id", name="uq_cp_version_cp"),
                      UniqueConstraint("template_version_id", "sort_order", name="uq_cp_version_order"),
                      Index("ix_cp_version_order", "template_version_id", "sort_order"),
                      CheckConstraint("numeric_min IS NULL OR numeric_max IS NULL OR numeric_min <= numeric_max",
                                      name="ck_cp_numeric_range"))
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    checkpoint_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("checkpoints.id"), nullable=False)
    template_version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("inspection_template_versions.id"), nullable=False)
    label: Mapped[str] = mapped_column(String(255), nullable=False)
    instruction: Mapped[str | None] = mapped_column(Text, nullable=True)
    acceptance_criteria: Mapped[str | None] = mapped_column(Text, nullable=True)
    result_type: Mapped[str] = mapped_column(
        Enum("PASS_FAIL", "NUMERIC", "TEXT", "SELECT", "GRADE", name="cp_result_type"),
        default="PASS_FAIL", nullable=False)
    is_required: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False)
    numeric_min: Mapped[float | None] = mapped_column(Numeric(14, 4), nullable=True)
    numeric_max: Mapped[float | None] = mapped_column(Numeric(14, 4), nullable=True)
    unit: Mapped[str | None] = mapped_column(String(32), nullable=True)
    select_options: Mapped[list | None] = mapped_column(JSON, nullable=True)
    ng_values: Mapped[list | None] = mapped_column(JSON, nullable=True)
    photo_required: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    config: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    checkpoint: Mapped[Checkpoint] = relationship()
    template_version: Mapped[InspectionTemplateVersion] = relationship(back_populates="checkpoint_versions")


class CheckpointAreaMapping(Base, TimestampMixin):
    __tablename__ = "checkpoint_area_mappings"
    __table_args__ = (UniqueConstraint("checkpoint_version_id", "area_id", name="uq_cp_area"),)
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    checkpoint_version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("checkpoint_versions.id"), nullable=False)
    area_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("production_areas.id"), nullable=False)
    is_applicable: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class SurfaceGrade(Base, TimestampMixin):
    __tablename__ = "surface_grades"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    code: Mapped[str] = mapped_column(String(8), unique=True, nullable=False)
    label: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class ReferencePhoto(Base, TimestampMixin):
    __tablename__ = "reference_photos"
    __table_args__ = (Index("ix_ref_photo_grade_active", "surface_grade_id", "is_active"),)
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    surface_grade_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("surface_grades.id"), nullable=False)
    part_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("parts.id"), nullable=True, index=True)
    area_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("production_areas.id"), nullable=True, index=True)
    object_key: Mapped[str] = mapped_column(String(512), nullable=False)
    thumbnail_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    content_type: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    caption: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)


# ---------------- Inspections ----------------
INSPECTION_STATUSES = ("DRAFT", "PENDING", "SUBMITTED", "APPROVED", "REJECTED", "UNDER_REVIEW", "CLOSED")
INSPECTION_KINDS = ("FPA", "PATROL", "CHANGEOVER")


class Inspection(Base, TimestampMixin):
    __tablename__ = "inspections"
    __table_args__ = (
        Index("ix_insp_status_submitted", "status", "submitted_at"),
        Index("ix_insp_machine_submitted", "machine_id", "submitted_at"),
        Index("ix_insp_inspector_created", "inspector_id", "created_at"),
        Index("ix_insp_area_status", "area_id", "status", "submitted_at"),
        Index("ix_insp_partrev_submitted", "part_revision_id", "submitted_at"),
        # Perf (docs/PERFORMANCE.md Finding 3): list/report/dashboard-recent
        # order + keyset cursor; filtered list ordering without a sort.
        Index("ix_insp_created_id", desc("created_at"), desc("id")),
        # Extended (slice F): trailing id+kind make the TV
        # latest-per-machine window scan covering (no temp B-tree
        # for the id tiebreak, no table fetch for the kind filter);
        # machine-filtered list ordering is still served by the
        # (machine_id, created_at) prefix.
        Index("ix_insp_machine_created", "machine_id",
              desc("created_at"), desc("id"), "inspection_kind"),
        # Register search scans in created order testing
        # number/batch/FK id-sets; covering so the LIKE scan never
        # fetches table rows (measured ~91ms -> ~7ms min @10k).
        Index("ix_insp_register_search", desc("created_at"), desc("id"),
              "inspection_number", "batch_lot", "machine_id", "area_id",
              "part_revision_id", "inspector_id"),
        Index("ix_insp_status_created", "status", desc("created_at")),
        # Perf (docs/PERFORMANCE.md dashboard p95): covering index for the
        # dashboard grouped scan GROUP BY area/machine/inspector/status
        # (created_at included so the QA-03 date filter stays index-only).
        # Without it SQLite planned index+table lookups (~213ms @50k).
        Index("ix_insp_dashboard_dims", "area_id", "machine_id",
              "inspector_id", "status", "created_at"),
        # Slice F scale probe (200 machines/1000 parts/10k inspections):
        # dashboard cache fingerprint is count+max(updated_at) on every
        # request; without this max() scanned the whole table and the
        # "warm" cache cost as much as a cold aggregation. kind+id lets
        # FPA-only aggregates subtract the (few) PATROL/CHANGEOVER rows
        # instead of joining every checkpoint row to inspections.
        Index("ix_insp_updated_at", "updated_at"),
        Index("ix_insp_kind_id", "inspection_kind", "id"),
        Index("ix_insp_kind_status", "inspection_kind", "status"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    inspection_number: Mapped[str | None] = mapped_column(String(32), unique=True, index=True, nullable=True)
    machine_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("machines.id"), nullable=False)
    area_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("production_areas.id"), nullable=False)
    part_revision_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("part_revisions.id"), nullable=False)
    template_version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("inspection_template_versions.id"), nullable=False)
    inspector_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    status: Mapped[str] = mapped_column(Enum(*INSPECTION_STATUSES, name="inspection_status"),
                                        default="DRAFT", nullable=False)
    surface_grade_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("surface_grades.id"), nullable=True)
    grade_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    batch_lot: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # SQM-2 genealogy: active material lot linked at FPA start
    # (Supplier -> GRN -> Batch -> IQC -> FPA). Nullable: legacy /
    # no-lot inspections stay valid; when set, the lot must be
    # IQC ACCEPTED/RELEASED and unexpired (409 otherwise).
    material_batch_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("material_batches.id"), nullable=True, index=True)
    # Module 2 ILUO: frozen skill-gate stamp when the operator was
    # below the required level at create (WARN allowed, or a QE/QM
    # temporary override applied). Null = met the level (or legacy).
    skill_warning: Mapped[dict | None] = mapped_column(
        JSON, nullable=True)
    status_reasons: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    status_inputs_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    rule_set_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Phase 1: FPA validity + inspection kind. valid_until is stamped
    # only on the transition INTO APPROVED (submit auto-approve or QE
    # review APPROVE); an already-APPROVED record is never modified.
    # inspection_kind separates FPA from later PATROL/CHANGEOVER records
    # so first-pass KPIs count FPA only.
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    inspection_kind: Mapped[str] = mapped_column(
        Enum("FPA", "PATROL", "CHANGEOVER", name="inspection_kind"),
        default="FPA", server_default="FPA", nullable=False)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    client_created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    device_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    legal_hold: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    revision_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    machine: Mapped[Machine] = relationship()
    area: Mapped[ProductionArea] = relationship()
    part_revision: Mapped[PartRevision] = relationship()
    inspector: Mapped[User] = relationship()
    surface_grade: Mapped[SurfaceGrade | None] = relationship()
    checkpoint_results: Mapped[list["InspectionCheckpoint"]] = relationship(back_populates="inspection")
    barcodes: Mapped[list["InspectionBarcode"]] = relationship(back_populates="inspection")
    photos: Mapped[list["InspectionPhoto"]] = relationship(back_populates="inspection")


class InspectionCheckpoint(Base, TimestampMixin):
    __tablename__ = "inspection_checkpoints"
    __table_args__ = (UniqueConstraint("inspection_id", "checkpoint_id", name="uq_insp_cp"),
                      Index("ix_insp_cp_verdict", "checkpoint_id", "verdict"),
                      # Perf: dashboard OK/NG counts + NG pareto filter on
                      # verdict first (docs/PERFORMANCE.md Finding 3).
                      Index("ix_insp_cp_verdict_cp", "verdict", "checkpoint_id"),
                      # Perf: narrow verdict-only index for the dashboard
                      # PASS/NG count, which scans ~845k entries @50k
                      # inspections; carrying checkpoint_id (UUID) in every
                      # entry made that scan ~100ms. NG pareto / report NG
                      # codes still use ix_insp_cp_verdict_cp above.
                      Index("ix_insp_cp_verdict_count", "verdict"),
                      # Dashboard fingerprint max(updated_at): see
                      # ix_insp_updated_at (200k checkpoint rows @10k
                      # inspections scanned per warm dashboard hit).
                      Index("ix_insp_cp_updated_at", "updated_at"))
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    inspection_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("inspections.id"), nullable=False, index=True)
    checkpoint_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("checkpoints.id"), nullable=False)
    checkpoint_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("checkpoint_versions.id"), nullable=True)
    snapshot: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    result_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    numeric_value: Mapped[float | None] = mapped_column(Numeric(14, 4), nullable=True)
    verdict: Mapped[str] = mapped_column(Enum("PASS", "NG", "NA", "UNSET", name="cp_verdict"),
                                         default="UNSET", nullable=False)
    remark: Mapped[str | None] = mapped_column(Text, nullable=True)
    inspection: Mapped[Inspection] = relationship(back_populates="checkpoint_results")
    checkpoint: Mapped[Checkpoint] = relationship()


class InspectionBarcode(Base, TimestampMixin):
    __tablename__ = "inspection_barcodes"
    __table_args__ = (UniqueConstraint("inspection_id", "barcode_type", name="uq_insp_barcode_type"),
                      Index("ix_barcode_normalized", "normalized_value"),
                      Index("ix_barcode_type_normalized", "barcode_type", "normalized_value"))
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    inspection_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("inspections.id"), nullable=False, index=True)
    barcode_type: Mapped[str] = mapped_column(
        Enum("INTERNAL", "EXTERNAL", "BIN_CARD", name="barcode_type"), nullable=False)
    value: Mapped[str] = mapped_column(String(128), nullable=False)
    normalized_value: Mapped[str] = mapped_column(String(128), nullable=False)
    scan_source: Mapped[str] = mapped_column(Enum("SCAN", "MANUAL", name="scan_source"),
                                             default="SCAN", nullable=False)
    manual_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    scanned_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    scanned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    validation_status: Mapped[str] = mapped_column(
        Enum("VALID", "INVALID_FORMAT", "DUPLICATE_WARNING", "UNCHECKED", name="barcode_validation"),
        default="UNCHECKED", nullable=False)
    validated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    inspection: Mapped[Inspection] = relationship(back_populates="barcodes")


class InspectionPhoto(Base, TimestampMixin):
    __tablename__ = "inspection_photos"
    __table_args__ = (Index("ix_photo_insp_status", "inspection_id", "upload_status"),
                      CheckConstraint("size_bytes >= 0 AND size_bytes <= 10485760", name="ck_photo_size"))
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    inspection_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("inspections.id"), nullable=False)
    checkpoint_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("checkpoints.id"), nullable=True)
    photo_type: Mapped[str] = mapped_column(String(32), default="CHECKPOINT", nullable=False)
    object_key: Mapped[str] = mapped_column(String(512), unique=True, nullable=False)
    thumbnail_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    content_type: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    upload_status: Mapped[str] = mapped_column(
        Enum("PENDING_UPLOAD", "UPLOADING", "READY", "QUARANTINED", "FAILED", name="photo_status"),
        default="PENDING_UPLOAD", nullable=False)
    caption: Mapped[str | None] = mapped_column(String(255), nullable=True)
    captured_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finalized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    inspection: Mapped[Inspection] = relationship(back_populates="photos")


class QualityReview(Base, TimestampMixin):
    __tablename__ = "quality_reviews"
    __table_args__ = (Index("ix_review_insp_created", "inspection_id", "created_at"),
                      Index("ix_review_reviewer_created", "reviewer_id", "created_at"),
                      Index("ix_review_updated_at", "updated_at"))
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    inspection_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("inspections.id"), nullable=False)
    reviewer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    action: Mapped[str] = mapped_column(
        Enum("APPROVE", "REJECT_CONFIRM", "REQUEST_REVISION", "CLOSE", "ESCALATE", "COMMENT",
             name="review_action"), nullable=False)
    from_status: Mapped[str] = mapped_column(String(32), nullable=False)
    to_status: Mapped[str] = mapped_column(String(32), nullable=False)
    reason_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)


class InspectionRevision(Base, TimestampMixin):
    __tablename__ = "inspection_revisions"
    __table_args__ = (UniqueConstraint("inspection_id", "revision_number", name="uq_insp_revision"),)
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    inspection_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("inspections.id"), nullable=False, index=True)
    superseding_inspection_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("inspections.id"), nullable=True)
    revision_number: Mapped[int] = mapped_column(Integer, nullable=False)
    requested_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        Enum("REQUESTED", "IN_PROGRESS", "COMPLETED", "CANCELLED", name="revision_status"),
        default="IN_PROGRESS", nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# ---------------- Platform ----------------
class Notification(Base, TimestampMixin):
    __tablename__ = "notifications"
    __table_args__ = (Index("ix_notif_user_created", "user_id", "created_at"),
                      Index("ix_notif_user_unread", "user_id", "is_read", "created_at"))
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    type: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    entity_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    entity_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    dedupe_key: Mapped[str | None] = mapped_column(String(255), unique=True, nullable=True)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    push_status: Mapped[str] = mapped_column(
        Enum("NOT_REQUIRED", "PENDING", "SENT_SANDBOX", "SENT", "FAILED", name="push_status"),
        default="SENT_SANDBOX", nullable=False)
    push_attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    # uq_audit_prev_hash (FPA-QA-008): one child per parent hash, so
    # concurrent appends cannot fork the chain even if the append
    # lock is bypassed (NULLs stay exempt for pre-chain legacy rows).
    __table_args__ = (Index("ix_audit_entity", "entity_type", "entity_id", "created_at"),
                      Index("ix_audit_actor", "actor_id", "created_at"),
                      Index("ix_audit_action", "action", "created_at"),
                      # Unfiltered / date-range / cursor list + hash-chain
                      # verify order by (created_at, id); the three
                      # indexes above all lead with a filter column, so
                      # the default newest-first page scanned + sorted
                      # this append-only (fastest-growing) table.
                      Index("ix_audit_created_id", "created_at", "id"),
                      Index("uq_audit_prev_hash", "prev_hash", unique=True))
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    actor_role: Mapped[str | None] = mapped_column(String(32), nullable=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    before: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    after: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    device_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    correlation_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    prev_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    entry_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    # Hash format version (FPA-QA-008): 1 = legacy canonical content
    # (prev/actor/action/entity/before/after); 2 additionally covers
    # created_at, actor_role, ip_address and correlation_id. Rows
    # written before v2 keep verifying under v1 (see audit_verify).
    hash_version: Mapped[int] = mapped_column(
        Integer, default=2, server_default="1", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class ReportExport(Base, TimestampMixin):
    __tablename__ = "report_exports"
    __table_args__ = (Index("ix_report_user_created", "requested_by", "created_at"),)
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    report_code: Mapped[str] = mapped_column(String(8), nullable=False)
    format: Mapped[str] = mapped_column(Enum("EXCEL", "PDF", name="report_format"), nullable=False)
    parameters: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    status: Mapped[str] = mapped_column(
        Enum("PENDING", "RUNNING", "COMPLETED", "FAILED", "EXPIRED", name="report_status"),
        default="PENDING", nullable=False)
    object_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    row_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    requested_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    downloaded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    download_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class DeviceSyncRecord(Base, TimestampMixin):
    __tablename__ = "device_sync_records"
    __table_args__ = (Index("ix_sync_user_started", "user_id", "started_at"),)
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    device_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    app_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    platform: Mapped[str | None] = mapped_column(String(16), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    operations_applied: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    operations_failed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    conflicts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    client_clock_skew_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)


class ApplicationSetting(Base):
    __tablename__ = "application_settings"
    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value: Mapped[object] = mapped_column(JSON, nullable=False)
    value_type: Mapped[str] = mapped_column(Enum("STRING", "INT", "BOOL", "JSON", name="setting_type"),
                                            default="JSON", nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class PushDevice(Base, TimestampMixin):
    __tablename__ = "push_devices"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    device_id: Mapped[str] = mapped_column(String(128), nullable=False)
    push_token: Mapped[str] = mapped_column(String(512), nullable=False)
    platform: Mapped[str | None] = mapped_column(String(16), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    __table_args__ = (UniqueConstraint("user_id", "device_id", name="uq_push_user_device"),)


class PasswordResetToken(Base, TimestampMixin):
    """Single-use, expiring password-reset token (FPA-QA-016).

    Only the SHA-256 hash is stored; the raw token exists solely in
    the email/console stub sent to the account holder.
    """
    __tablename__ = "password_reset_tokens"
    # FPA-QA-014 pattern: unique constraint + plain index exactly as
    # migrated; Column(unique=True, index=True) declares a UNIQUE index
    # and makes `alembic check` report drift on a fresh DB.
    __table_args__ = (
        Index("ix_pwreset_user_created", "user_id", "created_at"),
        UniqueConstraint("token_hash"),
        Index("ix_password_reset_tokens_token_hash", "token_hash"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    requested_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)


class PushDispatchLog(Base, TimestampMixin):
    """One row per push dispatch attempt (FPA-QA-016).

    With the sandbox sender this is the recording that a dispatch
    *would* have happened; status SENT_SANDBOX must never be read as
    delivered to a device. See app/push_dispatch.py.
    """
    __tablename__ = "push_dispatch_log"
    __table_args__ = (Index("ix_pushdispatch_notif", "notification_id"),
                      Index("ix_pushdispatch_user_created", "user_id", "created_at"))
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    notification_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("notifications.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    device_id: Mapped[str] = mapped_column(String(128), nullable=False)
    platform: Mapped[str | None] = mapped_column(String(16), nullable=True)
    provider: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
