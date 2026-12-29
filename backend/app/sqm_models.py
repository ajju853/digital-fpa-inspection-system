"""Supplier Quality Management (SQM) Phase 1 entities.

Internal-only V1: no external supplier login exists. The schema is
portal-ready only (suppliers.external_portal_enabled defaults False
and is never settable through the API in V1; no SUPPLIER_USER role).

Invariants:
- suppliers soft-delete only (deleted_at); supplier_code SUP-XXXX is
  UNIQUE forever, so GRN/SCAR history can never lose its vendor.
  New suppliers start PROBATION + UNRATED with cached_score NULL —
  a score is computed by SQM-3 scorecards, never typed in (the API
  rejects cached_score / quality_tier overrides).
- supplier_materials is the Approved Supplier List (ASL):
  UNIQUE(supplier_id, part_id, material_category). DELETE only
  soft-suspends (approval_status=SUSPENDED) for GRN traceability.
- grn_receipts client_event_id UNIQUE makes GRN creation idempotent
  (offline/store retries replay, never duplicate). received_by is
  the segregation anchor: SQM-2 IQC inspector must differ.
- material_batches CHECK qty_received = qty_available +
  qty_quarantined + qty_consumed + qty_returned, every bucket >= 0.
  Lots start PENDING_IQC with the full quantity quarantined:
  nothing is available to production before IQC (SQM-2) releases it.
  internal_lot_code MAT-YYYY-XXXX is the printed lot-QR identity.
"""
import uuid
from datetime import datetime, timezone

from sqlalchemy import (Boolean, CheckConstraint, Date, DateTime, Enum,
                        Float, ForeignKey, Index, Integer, JSON, Numeric,
                        String, Text, UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import Uuid

from .database import Base
from .models import TimestampMixin


def _uuid():
    return uuid.uuid4()


def _now():
    return datetime.now(timezone.utc)


SUPPLIER_STATUSES = ("PROBATION", "APPROVED", "CONDITIONAL", "BLOCKED",
                     "INACTIVE")
# CRITICAL = composite < tier_c_min or >= critical rejects (SQM-3).
QUALITY_TIERS = ("A", "B", "C", "CRITICAL", "UNRATED")
MATERIAL_CATEGORIES = ("RAW_MATERIAL", "BOUGHT_OUT", "SUB_ASSEMBLY",
                       "PACKAGING")
INSPECTION_MODES = ("NORMAL", "TIGHTENED", "SKIP_LOT")
ASL_STATUSES = ("APPROVED", "PROBATION", "SUSPENDED")
GRN_STATUSES = ("RECEIVED", "PARTIALLY_ACCEPTED", "ACCEPTED",
                "REJECTED", "RETURNED", "CANCELLED")
IQC_STATUSES = ("PENDING_IQC", "ACCEPTED", "ON_HOLD", "REJECTED",
                "RELEASED", "RETURNED", "EXPIRED", "CONSUMED")


class Supplier(Base, TimestampMixin):
    __tablename__ = "suppliers"
    __table_args__ = (
        UniqueConstraint("supplier_code", name="uq_supplier_code"),
        Index("ix_suppliers_status", "approval_status"),
        Index("ix_suppliers_tier", "quality_tier"),
        CheckConstraint(
            "cached_score IS NULL OR "
            "(cached_score >= 0 AND cached_score <= 100)",
            name="ck_supplier_cached_score_range"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True,
                                          default=_uuid)
    supplier_code: Mapped[str] = mapped_column(String(16),
                                               nullable=False)
    legal_name: Mapped[str] = mapped_column(String(255), nullable=False)
    contact_person: Mapped[str | None] = mapped_column(
        String(128), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    gst_or_tax_id: Mapped[str | None] = mapped_column(
        String(32), nullable=True)
    approval_status: Mapped[str] = mapped_column(
        Enum(*SUPPLIER_STATUSES, name="supplier_approval_status"),
        default="PROBATION", nullable=False)
    quality_tier: Mapped[str] = mapped_column(
        Enum(*QUALITY_TIERS, name="supplier_quality_tier"),
        default="UNRATED", nullable=False)
    # SQM-3 scorecard cache; NULL = No Data (never a fabricated 100).
    cached_score: Mapped[float | None] = mapped_column(
        Float, nullable=True)
    # Reserved for a future external portal (V2). Always False in V1.
    external_portal_enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False)
    approved_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    status_remarks: Mapped[str | None] = mapped_column(
        Text, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1,
                                         nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)


class SupplierMaterial(Base, TimestampMixin):
    """One ASL mapping: this supplier may supply this part/category."""
    __tablename__ = "supplier_materials"
    __table_args__ = (
        UniqueConstraint("supplier_id", "part_id", "material_category",
                         name="uq_supplier_material_asl"),
        Index("ix_supplier_materials_part", "part_id"),
        Index("ix_supplier_materials_supplier_status",
              "supplier_id", "approval_status"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True,
                                          default=_uuid)
    supplier_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("suppliers.id"), nullable=False)
    part_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("parts.id"), nullable=False)
    part_revision_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("part_revisions.id"), nullable=True)
    material_category: Mapped[str] = mapped_column(
        Enum(*MATERIAL_CATEGORIES, name="supplier_material_category"),
        nullable=False)
    supplier_part_code: Mapped[str | None] = mapped_column(
        String(64), nullable=True)
    inspection_mode: Mapped[str] = mapped_column(
        Enum(*INSPECTION_MODES, name="supplier_inspection_mode"),
        default="NORMAL", nullable=False)
    # SQM-2 IQC checklist template (inspection_templates.id); plain
    # UUID until IQC templates are modelled, validated on write.
    iqc_template_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, nullable=True)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False,
                                             nullable=False)
    approval_status: Mapped[str] = mapped_column(
        Enum(*ASL_STATUSES, name="supplier_material_status"),
        default="PROBATION", nullable=False)
    valid_until: Mapped[datetime | None] = mapped_column(
        Date, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1,
                                         nullable=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    supplier = relationship("Supplier")
    part = relationship("Part")
    part_revision = relationship("PartRevision")


class GrnReceipt(Base, TimestampMixin):
    """Goods Receipt Note: one supplier delivery, one or more lots."""
    __tablename__ = "grn_receipts"
    __table_args__ = (
        UniqueConstraint("grn_number", name="uq_grn_number"),
        UniqueConstraint("client_event_id",
                         name="uq_grn_client_event"),
        Index("ix_grn_supplier_received", "supplier_id", "received_at"),
        Index("ix_grn_status", "status"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True,
                                          default=_uuid)
    grn_number: Mapped[str] = mapped_column(String(20), nullable=False)
    client_event_id: Mapped[str] = mapped_column(String(128),
                                                 nullable=False)
    supplier_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("suppliers.id"), nullable=False)
    received_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    invoice_no: Mapped[str | None] = mapped_column(
        String(64), nullable=True)
    po_no: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(
        Enum(*GRN_STATUSES, name="grn_status"), default="RECEIVED",
        nullable=False)
    remarks: Mapped[str | None] = mapped_column(Text, nullable=True)
    # QM waiver trail when a BLOCKED supplier / missing-or-inactive
    # ASL mapping was explicitly overridden (audited, never silent).
    waiver_reason: Mapped[str | None] = mapped_column(
        Text, nullable=True)
    waiver_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    waiver_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    # COA (Certificate of Analysis) upload, upload_validation-checked.
    coa_object_key: Mapped[str | None] = mapped_column(
        String(512), nullable=True, unique=True)
    coa_file_name: Mapped[str | None] = mapped_column(
        String(255), nullable=True)
    coa_content_type: Mapped[str | None] = mapped_column(
        String(64), nullable=True)
    coa_size_bytes: Mapped[int | None] = mapped_column(
        Integer, nullable=True)
    coa_sha256: Mapped[str | None] = mapped_column(
        String(64), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1,
                                         nullable=False)
    supplier = relationship("Supplier")
    batches = relationship("MaterialBatch", back_populates="grn")


class MaterialBatch(Base, TimestampMixin):
    """One received lot. Quantities reconcile by CHECK constraint."""
    __tablename__ = "material_batches"
    __table_args__ = (
        UniqueConstraint("internal_lot_code",
                         name="uq_material_batch_lot_code"),
        Index("ix_material_batches_supplier", "supplier_id"),
        Index("ix_material_batches_part_iqc", "part_id", "iqc_status"),
        Index("ix_material_batches_grn", "grn_id"),
        CheckConstraint(
            "qty_received = qty_available + qty_quarantined + "
            "qty_consumed + qty_returned",
            name="ck_material_batch_qty_balance"),
        CheckConstraint(
            "qty_received > 0 AND qty_available >= 0 AND "
            "qty_quarantined >= 0 AND qty_consumed >= 0 AND "
            "qty_returned >= 0",
            name="ck_material_batch_qty_nonnegative"),
        CheckConstraint(
            "expiry_date IS NULL OR mfg_date IS NULL OR "
            "expiry_date >= mfg_date",
            name="ck_material_batch_expiry_after_mfg"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True,
                                          default=_uuid)
    internal_lot_code: Mapped[str] = mapped_column(String(20),
                                                   nullable=False)
    grn_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("grn_receipts.id"), nullable=False)
    supplier_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("suppliers.id"), nullable=False)
    supplier_material_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("supplier_materials.id"), nullable=True)
    part_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("parts.id"), nullable=False)
    part_revision_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("part_revisions.id"), nullable=True)
    material_category: Mapped[str] = mapped_column(
        Enum(*MATERIAL_CATEGORIES, name="material_batch_category"),
        nullable=False)
    supplier_batch_no: Mapped[str] = mapped_column(String(128),
                                                   nullable=False)
    qty_received: Mapped[float] = mapped_column(
        Numeric(14, 3), nullable=False)
    qty_available: Mapped[float] = mapped_column(
        Numeric(14, 3), default=0, nullable=False)
    qty_quarantined: Mapped[float] = mapped_column(
        Numeric(14, 3), default=0, nullable=False)
    qty_consumed: Mapped[float] = mapped_column(
        Numeric(14, 3), default=0, nullable=False)
    qty_returned: Mapped[float] = mapped_column(
        Numeric(14, 3), default=0, nullable=False)
    unit: Mapped[str] = mapped_column(String(16), default="NOS",
                                      nullable=False)
    mfg_date: Mapped[datetime | None] = mapped_column(
        Date, nullable=True)
    expiry_date: Mapped[datetime | None] = mapped_column(
        Date, nullable=True)
    storage_bin: Mapped[str | None] = mapped_column(
        String(64), nullable=True)
    iqc_status: Mapped[str] = mapped_column(
        Enum(*IQC_STATUSES, name="material_batch_iqc_status"),
        default="PENDING_IQC", nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1,
                                         nullable=False)
    grn = relationship("GrnReceipt", back_populates="batches")
    supplier_material = relationship("SupplierMaterial")
    supplier = relationship("Supplier")
    part = relationship("Part")
    part_revision = relationship("PartRevision")


# ---------------- SQM Phase 2: IQC ----------------
IQC_VERDICTS = ("DRAFT", "ACCEPTED", "ON_HOLD", "REJECTED")
IQC_RESULT_VERDICTS = ("OK", "NG", "NA")
IQC_PHOTO_KINDS = ("PACKAGING", "LABEL", "COA", "DEFECT", "SAMPLE")


class IqcInspection(Base, TimestampMixin):
    """Incoming inspection of one material lot.

    Segregation invariant: inspector_id != grn.received_by, enforced
    server-side (403 + audit) on create/results/photos/submit.
    Verdict is computed on submit from results + ASL inspection
    mode, never typed in. ON_HOLD/REJECTED auto-link a quarantine
    hold (quarantine_id); REJECTED sets draft_scar_prompt (full
    SCAR is SQM-3, scar_id stays NULL until then).
    client_event_id UNIQUE makes offline create replay-safe.
    """
    __tablename__ = "iqc_inspections"
    __table_args__ = (
        UniqueConstraint("iqc_number", name="uq_iqc_number"),
        UniqueConstraint("client_event_id",
                         name="uq_iqc_client_event"),
        Index("ix_iqc_batch", "batch_id"),
        Index("ix_iqc_verdict_decided", "verdict", "decided_at"),
        Index("ix_iqc_supplier", "supplier_id"),
        # inspector_id is a list_iqc filter; list order is created_at.
        Index("ix_iqc_inspector_created", "inspector_id", "created_at"),
        CheckConstraint(
            "sample_qty >= 0 AND inspected_qty >= 0 AND "
            "rejected_qty >= 0 AND rejected_qty <= inspected_qty",
            name="ck_iqc_qty_sane"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True,
                                          default=_uuid)
    iqc_number: Mapped[str] = mapped_column(String(20), nullable=False)
    client_event_id: Mapped[str | None] = mapped_column(
        String(128), nullable=True)
    batch_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("material_batches.id"), nullable=False)
    supplier_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("suppliers.id"), nullable=False)
    inspector_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    # ASL inspection-mode snapshot at IQC start (mode may change
    # later; the decision must stay explainable).
    inspection_mode: Mapped[str] = mapped_column(
        Enum(*INSPECTION_MODES, name="iqc_inspection_mode"),
        default="NORMAL", nullable=False)
    sample_qty: Mapped[float] = mapped_column(
        Numeric(14, 3), default=0, nullable=False)
    inspected_qty: Mapped[float] = mapped_column(
        Numeric(14, 3), default=0, nullable=False)
    rejected_qty: Mapped[float] = mapped_column(
        Numeric(14, 3), default=0, nullable=False)
    verdict: Mapped[str] = mapped_column(
        Enum(*IQC_VERDICTS, name="iqc_verdict"), default="DRAFT",
        nullable=False)
    decision_reasons: Mapped[list] = mapped_column(
        JSON, default=list, nullable=False)
    decided_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    quarantine_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("quarantine_records.id"), nullable=True)
    # SQM-3 SCAR (ncr_records) link; plain UUID until SCAR fields
    # land — never a dangling FK to a table shape that will change.
    scar_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, nullable=True)
    draft_scar_prompt: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False)
    remarks: Mapped[str | None] = mapped_column(Text, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1,
                                         nullable=False)
    batch = relationship("MaterialBatch")
    supplier = relationship("Supplier")
    inspector = relationship("User", foreign_keys=[inspector_id])
    results: Mapped[list["IqcResult"]] = relationship(
        back_populates="iqc", cascade="all, delete-orphan",
        order_by="IqcResult.sort_order, IqcResult.created_at")
    photos: Mapped[list["IqcPhoto"]] = relationship(
        back_populates="iqc", cascade="all, delete-orphan",
        order_by="IqcPhoto.created_at")


class IqcResult(Base, TimestampMixin):
    """One checklist line: visual OK/NG/NA or numeric spec check.
    Numeric out-of-spec is forced NG server-side on save/submit."""
    __tablename__ = "iqc_results"
    __table_args__ = (
        Index("ix_iqc_results_iqc", "iqc_id"),
        CheckConstraint(
            "spec_min IS NULL OR spec_max IS NULL OR "
            "spec_min <= spec_max", name="ck_iqc_result_spec_range"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True,
                                          default=_uuid)
    iqc_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("iqc_inspections.id", ondelete="CASCADE"),
        nullable=False)
    check_label: Mapped[str] = mapped_column(String(255),
                                              nullable=False)
    is_mandatory: Mapped[bool] = mapped_column(
        Boolean, default=True, nullable=False)
    spec_min: Mapped[float | None] = mapped_column(
        Numeric(14, 4), nullable=True)
    spec_max: Mapped[float | None] = mapped_column(
        Numeric(14, 4), nullable=True)
    unit: Mapped[str | None] = mapped_column(String(32),
                                              nullable=True)
    measured_value: Mapped[float | None] = mapped_column(
        Numeric(14, 4), nullable=True)
    verdict: Mapped[str] = mapped_column(
        Enum(*IQC_RESULT_VERDICTS, name="iqc_result_verdict"),
        default="NA", nullable=False)
    remark: Mapped[str | None] = mapped_column(Text, nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0,
                                            nullable=False)
    iqc: Mapped[IqcInspection] = relationship(back_populates="results")


class IqcPhoto(Base, TimestampMixin):
    """IQC evidence photo/COA, upload_validation-checked (magic
    bytes, UUID object key, sha256, auth-gated download)."""
    __tablename__ = "iqc_photos"
    __table_args__ = (
        UniqueConstraint("object_key", name="uq_iqc_photo_object_key"),
        Index("ix_iqc_photos_iqc_kind", "iqc_id", "kind"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True,
                                          default=_uuid)
    iqc_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("iqc_inspections.id", ondelete="CASCADE"),
        nullable=False)
    kind: Mapped[str] = mapped_column(
        Enum(*IQC_PHOTO_KINDS, name="iqc_photo_kind"),
        nullable=False)
    object_key: Mapped[str] = mapped_column(String(512),
                                            nullable=False)
    file_name: Mapped[str | None] = mapped_column(String(255),
                                                  nullable=True)
    content_type: Mapped[str] = mapped_column(String(64),
                                              nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    uploaded_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    iqc: Mapped[IqcInspection] = relationship(back_populates="photos")


# ---------------- SQM Phase 3: scorecard config + SCAR outbox ----------------
SCORECARD_DISCLAIMER = (
    "DEMO defaults (is_demo=True): tier bands, weights and the "
    "effectiveness clean-lot count are not plant SOP until the "
    "Quality Manager approves them with an SOP reference "
    "(approved_by / sop_ref). Scores are computed from decided "
    "IQC lots only; zero or below-minimum lots show No Data / "
    "UNRATED, never a fabricated score.")


class SupplierScorecardConfig(Base, TimestampMixin):
    """Versioned scorecard policy. Exactly one row is_active; QM
    creates a new version (never edits history in place), so a
    score can always be explained by the config that produced it.
    Weights are percentages summing to 100 (service-validated)."""
    __tablename__ = "supplier_scorecard_configs"
    __table_args__ = (
        UniqueConstraint("version_no",
                         name="uq_scorecard_config_version"),
        Index("ix_scorecard_config_active", "is_active"),
        CheckConstraint(
            "acceptance_weight >= 0 AND scar_timeliness_weight >= 0 "
            "AND repeat_penalty_weight >= 0",
            name="ck_scorecard_weights_nonnegative"),
        CheckConstraint(
            "tier_c_min >= 0 AND tier_c_min < tier_b_min "
            "AND tier_b_min < tier_a_min AND tier_a_min <= 100",
            name="ck_scorecard_tier_order"),
        CheckConstraint(
            "min_lots >= 1 AND critical_reject_count >= 1 "
            "AND effectiveness_clean_lots >= 1 "
            "AND scar_response_days >= 1 AND repeat_window_days >= 1 "
            "AND repeat_threshold >= 2",
            name="ck_scorecard_counts_positive"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True,
                                          default=_uuid)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True,
                                            nullable=False)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=True,
                                          nullable=False)
    sop_ref: Mapped[str | None] = mapped_column(String(128),
                                                nullable=True)
    disclaimer: Mapped[str] = mapped_column(
        Text, default=SCORECARD_DISCLAIMER, nullable=False)
    acceptance_weight: Mapped[float] = mapped_column(
        Float, default=60.0, nullable=False)
    scar_timeliness_weight: Mapped[float] = mapped_column(
        Float, default=25.0, nullable=False)
    repeat_penalty_weight: Mapped[float] = mapped_column(
        Float, default=15.0, nullable=False)
    tier_a_min: Mapped[float] = mapped_column(Float, default=95.0,
                                              nullable=False)
    tier_b_min: Mapped[float] = mapped_column(Float, default=85.0,
                                              nullable=False)
    tier_c_min: Mapped[float] = mapped_column(Float, default=70.0,
                                              nullable=False)
    min_lots: Mapped[int] = mapped_column(Integer, default=5,
                                          nullable=False)
    critical_reject_count: Mapped[int] = mapped_column(
        Integer, default=3, nullable=False)
    effectiveness_clean_lots: Mapped[int] = mapped_column(
        Integer, default=3, nullable=False)
    scar_response_days: Mapped[int] = mapped_column(
        Integer, default=7, nullable=False)
    repeat_window_days: Mapped[int] = mapped_column(
        Integer, default=30, nullable=False)
    repeat_threshold: Mapped[int] = mapped_column(
        Integer, default=2, nullable=False)
    approved_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)


SQM_OUTBOX_KINDS = ("SCAR_OVERDUE",)
SQM_OUTBOX_STATUSES = ("PENDING", "SENT", "FAILED")


class SqmNotificationOutbox(Base, TimestampMixin):
    """Durable SCAR-overdue reminder outbox (patrol pattern): a row
    with UNIQUE dedupe_key is persisted BEFORE dispatch, so a
    restart or repeated sweep can never remind twice for the same
    SCAR + due date + role. PENDING rows dispatch on the next sweep."""
    __tablename__ = "sqm_notification_outbox"
    __table_args__ = (
        UniqueConstraint("dedupe_key", name="uq_sqm_outbox_dedupe"),
        Index("ix_sqm_outbox_status", "status", "created_at"),
        Index("ix_sqm_outbox_ncr", "ncr_id"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True,
                                          default=_uuid)
    dedupe_key: Mapped[str] = mapped_column(String(255),
                                            nullable=False)
    ncr_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("ncr_records.id"), nullable=False)
    kind: Mapped[str] = mapped_column(
        Enum(*SQM_OUTBOX_KINDS, name="sqm_outbox_kind"),
        default="SCAR_OVERDUE", nullable=False)
    target_role: Mapped[str] = mapped_column(String(32),
                                             nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        Enum(*SQM_OUTBOX_STATUSES, name="sqm_outbox_status"),
        default="PENDING", nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0,
                                          nullable=False)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
