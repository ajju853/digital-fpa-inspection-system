"""Operator Skill Matrix / ILUO tables (Module 2).

Kept in a separate module (like gauge_models) so core models stay
untouched apart from the inspections.skill_warning stamp; importing
this module registers the tables on the shared Base metadata
(main.py and alembic/env.py do).

Honest-data rules:
- A missing skill_certifications row means level "0" / Unassigned.
  Nothing here invents a certification.
- The shipped policy row is a DEMO proposal (WARN, min level L,
  30-day expiry warning, 12-month validity, is_demo=True) until the
  Quality Manager confirms it via PUT /skills/policy, which clears
  is_demo. WARN never blocks existing FPA flows.
- Four-eyes is a DB CHECK as well as a service rule: the assessor
  who certifies and the QE/QM who approves a temporary override can
  never be the operator themselves.
"""
import uuid
from datetime import datetime, timezone

from sqlalchemy import (Boolean, text, CheckConstraint, DateTime, ForeignKey,
                        Index, Integer, String, Text, UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import Uuid

from .database import Base


def _uuid():
    return uuid.uuid4()


def _now():
    return datetime.now(timezone.utc)


# ILUO ladder: 0 Unassigned, I trainee (supervised), L independent,
# U can train others, O expert / can assess.
SKILL_LEVELS = ("0", "I", "L", "U", "O")
ENFORCEMENT_MODES = ("WARN", "BLOCK")
CERT_STATUSES = ("ACTIVE", "REVOKED")


class SkillPolicy(Base):
    """Versioned enforcement policy; latest version_no is current."""
    __tablename__ = "skill_policies"
    __table_args__ = (
        CheckConstraint("enforcement_mode IN ('WARN','BLOCK')",
                        name="ck_skill_policy_mode"),
        CheckConstraint(
            "min_independent_level IN ('0','I','L','U','O')",
            name="ck_skill_policy_min_level"),
        CheckConstraint("expiry_warn_days >= 0 AND expiry_warn_days <= 365",
                        name="ck_skill_policy_warn_days"),
        CheckConstraint(
            "default_validity_months >= 1 AND default_validity_months <= 120",
            name="ck_skill_policy_validity"),
        UniqueConstraint("version_no", name="uq_skill_policy_version"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True,
                                          default=_uuid)
    enforcement_mode: Mapped[str] = mapped_column(
        String(8), default="WARN", server_default="WARN", nullable=False)
    min_independent_level: Mapped[str] = mapped_column(
        String(1), default="L", server_default="L", nullable=False)
    expiry_warn_days: Mapped[int] = mapped_column(
        Integer, default=30, server_default="30", nullable=False)
    default_validity_months: Mapped[int] = mapped_column(
        Integer, default=12, server_default="12", nullable=False)
    is_demo: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("true"), nullable=False)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now,
        nullable=False)


class SkillCertification(Base):
    """One current certification per operator x machine (UNIQUE).

    Re-certification updates this row (level/dates/assessor); the
    audit log carries before/after so history is never silent.
    Expiry is derived from expires_at, never stored as a status.
    """
    __tablename__ = "skill_certifications"
    __table_args__ = (
        UniqueConstraint("user_id", "machine_id",
                         name="uq_skill_cert_user_machine"),
        CheckConstraint("level IN ('0','I','L','U','O')",
                        name="ck_skill_cert_level"),
        CheckConstraint("status IN ('ACTIVE','REVOKED')",
                        name="ck_skill_cert_status"),
        CheckConstraint("assessed_by IS NULL OR assessed_by <> user_id",
                        name="ck_skill_cert_no_self_assess"),
        CheckConstraint(
            "certified_at IS NULL OR expires_at IS NULL"
            " OR expires_at > certified_at",
            name="ck_skill_cert_dates"),
        Index("ix_skill_cert_machine_level", "machine_id", "level",
              "status"),
        Index("ix_skill_cert_expires", "expires_at", "status"),
        Index("ix_skill_cert_user", "user_id"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True,
                                          default=_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    machine_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("machines.id"), nullable=False)
    level: Mapped[str] = mapped_column(String(1), default="0",
                                       nullable=False)
    certified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    assessed_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    evidence_storage_key: Mapped[str | None] = mapped_column(
        String(512), nullable=True)
    status: Mapped[str] = mapped_column(
        String(16), default="ACTIVE", server_default="ACTIVE",
        nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now,
        nullable=False)
    user: Mapped["object"] = relationship(
        "User", foreign_keys=[user_id])
    machine: Mapped["object"] = relationship("Machine")
    assessor: Mapped["object"] = relationship(
        "User", foreign_keys=[assessed_by])


class SkillOverride(Base):
    """QE/QM temporary sign-off letting an under-level operator run
    one machine for at most 12 hours (service-enforced cap)."""
    __tablename__ = "skill_overrides"
    __table_args__ = (
        CheckConstraint("approved_by <> user_id",
                        name="ck_skill_override_no_self_approve"),
        CheckConstraint("valid_until > created_at",
                        name="ck_skill_override_window"),
        Index("ix_skill_override_user_machine_until", "user_id",
              "machine_id", "valid_until"),
        Index("ix_skill_override_inspection", "inspection_id"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True,
                                          default=_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    machine_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("machines.id"), nullable=False)
    inspection_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("inspections.id"), nullable=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    approved_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    valid_until: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    user: Mapped["object"] = relationship(
        "User", foreign_keys=[user_id])
    machine: Mapped["object"] = relationship("Machine")
    approver: Mapped["object"] = relationship(
        "User", foreign_keys=[approved_by])
