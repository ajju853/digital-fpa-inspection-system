"""NCR + 8D / CAPA entities (Phase 3).

Severity-based discipline (correction over a one-size 8D):
- MINOR: simple correction / containment only. No full 8D, no
  5-Why, no effectiveness check is required to close — a verified
  correction/containment action is enough.
- MAJOR / CRITICAL: full 8D (D1..D8) + 5-Why (>=3) + CAPA +
  independent effectiveness PASS + D7 preventive note are all
  mandatory before closure. Severity can be escalated (never
  silently downgraded) and the stricter gates then apply.

Invariants: ncr_number unique NCR-YYYY-XXXX; client_event_id unique
(idempotent create replay); five-whys unique per (ncr_id, level
1..5); CAPA four-eyes verified_by != owner_id is enforced in the
service and mirrored by a CHECK where both are set. No DELETE
routes: an NCR closes or is cancelled, never disappears.
"""
import uuid
from datetime import datetime, timezone

from sqlalchemy import (Boolean, CheckConstraint, Date, DateTime, Enum,
                        ForeignKey, Index, Integer, JSON, String, Text,
                        UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import Uuid

from .database import Base
from .models import TimestampMixin


def _uuid():
    return uuid.uuid4()


def _now():
    return datetime.now(timezone.utc)


SEVERITIES = ("MINOR", "MAJOR", "CRITICAL")
SEVERITY_RANK = {"MINOR": 1, "MAJOR": 2, "CRITICAL": 3}
FULL_8D_SEVERITIES = ("MAJOR", "CRITICAL")
SOURCE_TYPES = ("FPA_NG", "PATROL_NG", "REPEAT_ALERT", "MANUAL",
                "IQC_REJECT")
# SQM-3: a SCAR is an ncr_records row with ncr_kind=SUPPLIER_SCAR
# (zero duplicate table; 5-Why/8D/CAPA/four-eyes/effectiveness reused).
NCR_KINDS = ("INTERNAL_NCR", "SUPPLIER_SCAR")
SCAR_DISCIPLINES = ("QUICK_CAPA", "FULL_8D")
STAGES = ("D1", "D2", "D3", "D4", "D5", "D6", "D7", "D8")
STAGE_LABELS = {
    "D1": "Team", "D2": "Problem", "D3": "Contain",
    "D4": "Root Cause", "D5": "Corrective", "D6": "Verify",
    "D7": "Prevent", "D8": "Close",
}
NCR_STATUSES = ("OPEN", "CLOSED", "CANCELLED")
EFFECTIVENESS_STATUSES = ("NOT_CHECKED", "MONITORING", "PASS", "FAIL")
ACTION_TYPES = ("CONTAINMENT", "CORRECTION", "CORRECTIVE", "PREVENTIVE")
ACTION_STATUSES = ("OPEN", "IN_PROGRESS", "DONE", "VERIFIED")


class NcrRecord(Base, TimestampMixin):
    __tablename__ = "ncr_records"
    __table_args__ = (
        UniqueConstraint("ncr_number", name="uq_ncr_number"),
        UniqueConstraint("client_event_id", name="uq_ncr_client_event"),
        Index("ix_ncr_status_severity", "status", "severity"),
        Index("ix_ncr_stage_created", "current_stage", "created_at"),
        Index("ix_ncr_machine_status", "machine_id", "status"),
        Index("ix_ncr_owner_status", "owner_id", "status"),
        Index("ix_ncr_inspection", "inspection_id"),
        Index("ix_ncr_quarantine", "quarantine_id"),
        Index("ix_ncr_kind_supplier_status", "ncr_kind", "supplier_id",
              "status"),
        Index("ix_ncr_material_batch", "material_batch_id"),
        # part_id is a list/report filter (ncr_service.list_records,
        # SQM SCAR aging) but led no index; list order is created_at.
        Index("ix_ncr_part_created", "part_id", "created_at"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True,
                                          default=_uuid)
    ncr_number: Mapped[str] = mapped_column(String(32), nullable=False)
    client_event_id: Mapped[str] = mapped_column(String(128),
                                                 nullable=False)
    source_type: Mapped[str] = mapped_column(
        Enum(*SOURCE_TYPES, name="ncr_source_type"),
        default="MANUAL", nullable=False)
    inspection_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("inspections.id"), nullable=True)
    quarantine_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("quarantine_records.id"), nullable=True)
    alert_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("repeat_defect_alerts.id"), nullable=True)
    # Nullable since SQM-3: a supplier SCAR is raised at incoming
    # IQC before any machine/area exists — never a fake machine.
    # Internal NCR creation still requires machine_id (service).
    machine_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("machines.id"), nullable=True)
    area_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("production_areas.id"), nullable=True)
    part_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("parts.id"), nullable=False)
    part_revision_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("part_revisions.id"), nullable=True)
    severity: Mapped[str] = mapped_column(
        Enum(*SEVERITIES, name="ncr_severity"),
        default="MAJOR", nullable=False)
    status: Mapped[str] = mapped_column(
        Enum(*NCR_STATUSES, name="ncr_status"),
        default="OPEN", nullable=False)
    current_stage: Mapped[str] = mapped_column(
        Enum(*STAGES, name="ncr_stage"), default="D1", nullable=False)
    problem_statement: Mapped[str] = mapped_column(Text, nullable=False)
    containment_summary: Mapped[str | None] = mapped_column(
        Text, nullable=True)
    # D7 preventive / systemic note (CP/SOP update) — mandatory to
    # close MAJOR/CRITICAL, optional for MINOR.
    preventive_summary: Mapped[str | None] = mapped_column(
        Text, nullable=True)
    team_user_ids: Mapped[list] = mapped_column(JSON, default=list,
                                                nullable=False)
    owner_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    created_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    due_date: Mapped[object | None] = mapped_column(Date, nullable=True)
    # Effectiveness verification (D6): mandatory PASS before closing
    # MAJOR/CRITICAL; recorded by someone other than the NCR owner.
    effectiveness_status: Mapped[str] = mapped_column(
        Enum(*EFFECTIVENESS_STATUSES, name="ncr_effectiveness_status"),
        default="NOT_CHECKED", nullable=False)
    effectiveness_note: Mapped[str | None] = mapped_column(
        Text, nullable=True)
    effectiveness_checked_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    effectiveness_checked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    effectiveness_due_date: Mapped[object | None] = mapped_column(
        Date, nullable=True)
    closed_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    closure_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    # --- SQM-3 supplier SCAR (additive, nullable for internal NCR) ---
    ncr_kind: Mapped[str] = mapped_column(
        Enum(*NCR_KINDS, name="ncr_kind"), default="INTERNAL_NCR",
        server_default="INTERNAL_NCR", nullable=False)
    supplier_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("suppliers.id"), nullable=True)
    material_batch_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("material_batches.id"), nullable=True)
    iqc_inspection_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("iqc_inspections.id"), nullable=True)
    scar_discipline: Mapped[str | None] = mapped_column(
        Enum(*SCAR_DISCIPLINES, name="scar_discipline"), nullable=True)
    defect_category: Mapped[str | None] = mapped_column(
        String(255), nullable=True)
    supplier_response_due_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    supplier_response_summary: Mapped[str | None] = mapped_column(
        Text, nullable=True)
    # Internal-only V1: QE logs the supplier's emailed reply; there
    # is no supplier login. received_at is when the reply arrived,
    # logged_by is the QE/QM who recorded it.
    supplier_response_received_at: Mapped[datetime | None] = \
        mapped_column(DateTime(timezone=True), nullable=True)
    supplier_response_logged_by: Mapped[uuid.UUID | None] = \
        mapped_column(ForeignKey("users.id"), nullable=True)
    # Effectiveness over the next N clean incoming lots (config
    # default 3, snapshotted at SCAR issue). Monitoring starts only
    # after the supplier reply + a verified corrective action.
    effectiveness_clean_lots_required: Mapped[int | None] = \
        mapped_column(Integer, nullable=True)
    effectiveness_clean_lots_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False)
    effectiveness_started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    reopened_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1,
                                         nullable=False)
    machine = relationship("Machine")
    area = relationship("ProductionArea")
    part = relationship("Part")
    part_revision = relationship("PartRevision")
    inspection = relationship("Inspection")
    quarantine = relationship("QuarantineRecord",
                              foreign_keys=[quarantine_id])
    owner = relationship("User", foreign_keys=[owner_id])
    creator = relationship("User", foreign_keys=[created_by])
    closed_by_user = relationship("User", foreign_keys=[closed_by])
    effectiveness_checker = relationship(
        "User", foreign_keys=[effectiveness_checked_by])
    supplier = relationship("Supplier")
    material_batch = relationship("MaterialBatch")
    supplier_response_logger = relationship(
        "User", foreign_keys=[supplier_response_logged_by])
    five_whys: Mapped[list["NcrFiveWhy"]] = relationship(
        back_populates="ncr", order_by="NcrFiveWhy.level")
    actions: Mapped[list["CapaAction"]] = relationship(
        back_populates="ncr",
        order_by="CapaAction.created_at, CapaAction.id")

    @property
    def requires_full_8d(self) -> bool:
        return self.severity in FULL_8D_SEVERITIES

    @property
    def is_scar(self) -> bool:
        return self.ncr_kind == "SUPPLIER_SCAR"

    @property
    def is_open(self) -> bool:
        return self.status == "OPEN"


class NcrFiveWhy(Base, TimestampMixin):
    __tablename__ = "ncr_five_whys"
    __table_args__ = (
        UniqueConstraint("ncr_id", "level", name="uq_ncr_five_why_level"),
        CheckConstraint("level >= 1 AND level <= 5",
                        name="ck_ncr_five_why_level"),
        Index("ix_ncr_five_why_ncr", "ncr_id"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True,
                                          default=_uuid)
    ncr_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("ncr_records.id"), nullable=False)
    level: Mapped[int] = mapped_column(Integer, nullable=False)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    answer: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_root_cause: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False)
    ncr: Mapped[NcrRecord] = relationship(back_populates="five_whys")


class CapaAction(Base, TimestampMixin):
    __tablename__ = "capa_actions"
    __table_args__ = (
        UniqueConstraint("completion_client_event_id",
                         name="uq_capa_completion_client_event"),
        CheckConstraint(
            "verified_by IS NULL OR verified_by <> owner_id",
            name="ck_capa_four_eyes"),
        Index("ix_capa_ncr_status", "ncr_id", "status"),
        Index("ix_capa_owner_status_due", "owner_id", "status",
              "due_date"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True,
                                          default=_uuid)
    ncr_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("ncr_records.id"), nullable=False)
    action_type: Mapped[str] = mapped_column(
        Enum(*ACTION_TYPES, name="capa_action_type"), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    owner_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    due_date: Mapped[object | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(
        Enum(*ACTION_STATUSES, name="capa_action_status"),
        default="OPEN", nullable=False)
    completion_note: Mapped[str | None] = mapped_column(
        Text, nullable=True)
    # Photo proof: validated + metadata-stripped via
    # upload_validation.sanitize_image_bytes before storage; the
    # sha256/size describe exactly the stored bytes.
    evidence_photo_key: Mapped[str | None] = mapped_column(
        String(512), nullable=True)
    evidence_content_type: Mapped[str | None] = mapped_column(
        String(64), nullable=True)
    evidence_sha256: Mapped[str | None] = mapped_column(
        String(64), nullable=True)
    evidence_size_bytes: Mapped[int | None] = mapped_column(
        Integer, nullable=True)
    completed_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    completion_client_event_id: Mapped[str | None] = mapped_column(
        String(128), nullable=True)
    verified_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    verification_note: Mapped[str | None] = mapped_column(
        Text, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1,
                                         nullable=False)
    ncr: Mapped[NcrRecord] = relationship(back_populates="actions")
    owner = relationship("User", foreign_keys=[owner_id])
    completed_by_user = relationship("User",
                                     foreign_keys=[completed_by])
    verified_by_user = relationship("User", foreign_keys=[verified_by])
