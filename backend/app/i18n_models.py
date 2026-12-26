"""Multi-language checkpoint translations + voice-remark tables.

Kept in a separate module (same pattern as bulk_import_models.py) so the
core models stay untouched; importing this module registers the tables on
the shared Base metadata (main.py and alembic/env.py import it).

Design invariants (docs/MULTI-LANGUAGE.md, docs/VOICE-REMARKS-RESEARCH.md):
- One canonical Checkpoint per code (CP-01..CP-20). Translations are
  display-only rows keyed by (checkpoint_id, language_code); a translated
  label is NEVER copied into inspection records / snapshots, so history
  stays consistent in every language and switching language can never
  change a result.
- VoiceRemark stores the inspector-reviewed transcript verbatim in the
  language it was spoken/typed. The server never translates or rewrites
  it. Audio is transcript-only by default: ``audio_stored`` stays False
  and ``audio_object_key`` stays NULL unless the company enables the
  ``voice.audio_storage_enabled`` application setting AND an approved
  capture/upload path is added (none exists yet — see research doc).
"""
import uuid
from datetime import datetime, timezone

from sqlalchemy import (Boolean, CheckConstraint, DateTime, ForeignKey,
                        Index, String, Text, UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import Uuid

from .database import Base

# Supported UI / voice languages. Adding a language = add its code here,
# add a mobile locale file (mobile/src/i18n/locales/<code>.ts) and let
# Quality enter checkpoint translations; no schema change is needed
# (language_code is a plain short string, validated in the router).
SUPPORTED_LANGUAGES = ("en", "hi", "mr")
DEFAULT_LANGUAGE = "en"


def _uuid():
    return uuid.uuid4()


def _now():
    return datetime.now(timezone.utc)


class CheckpointTranslation(Base):
    """Display translation of one canonical checkpoint into one language.

    ``is_reviewed`` defaults False: illustrative/machine-entered wording
    must be reviewed by the company Quality team before production use.
    The mobile app still shows unreviewed translations only with the
    canonical code visible, and falls back to English when a row is
    missing.
    """
    __tablename__ = "checkpoint_translations"
    __table_args__ = (
        UniqueConstraint("checkpoint_id", "language_code",
                         name="uq_cp_translation_lang"),
        Index("ix_cp_translation_lang", "language_code"),
        CheckConstraint("length(language_code) BETWEEN 2 AND 5",
                        name="ck_cp_translation_lang_len"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    checkpoint_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("checkpoints.id", ondelete="CASCADE"), nullable=False,
        index=True)
    language_code: Mapped[str] = mapped_column(String(5), nullable=False)
    label: Mapped[str] = mapped_column(String(255), nullable=False)
    instruction: Mapped[str | None] = mapped_column(Text, nullable=True)
    acceptance_criteria: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_reviewed: Mapped[bool] = mapped_column(Boolean, default=False,
                                              nullable=False)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class VoiceRemark(Base):
    """Inspector-reviewed remark transcript for one NG checkpoint.

    ``source`` is VOICE (speech-to-text, then reviewed/edited by the
    inspector before save) or MANUAL (typed; the always-available
    fallback). ``client_mutation_id`` makes offline-queue retries
    idempotent per inspector. The transcript is stored exactly as the
    inspector confirmed it — never translated, summarised or altered.
    """
    __tablename__ = "voice_remarks"
    __table_args__ = (
        UniqueConstraint("inspector_id", "client_mutation_id",
                         name="uq_voice_remark_client_mutation"),
        Index("ix_voice_remark_inspection", "inspection_id", "created_at"),
        Index("ix_voice_remark_checkpoint", "checkpoint_id"),
        CheckConstraint("length(language_code) BETWEEN 2 AND 5",
                        name="ck_voice_remark_lang_len"),
        CheckConstraint("source IN ('VOICE','MANUAL')",
                        name="ck_voice_remark_source"),
        CheckConstraint("length(trim(transcript)) > 0",
                        name="ck_voice_remark_transcript_nonempty"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    inspection_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("inspections.id", ondelete="CASCADE"), nullable=False)
    checkpoint_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("checkpoints.id"), nullable=False)
    inspector_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id"), nullable=False, index=True)
    transcript: Mapped[str] = mapped_column(Text, nullable=False)
    language_code: Mapped[str] = mapped_column(String(5), nullable=False)
    source: Mapped[str] = mapped_column(String(16), default="VOICE",
                                        nullable=False)
    # Transcript-only by default (company policy flag gates any future
    # audio storage; no upload path exists in this implementation).
    audio_stored: Mapped[bool] = mapped_column(Boolean, default=False,
                                               nullable=False)
    audio_object_key: Mapped[str | None] = mapped_column(String(512),
                                                         nullable=True)
    client_mutation_id: Mapped[str | None] = mapped_column(String(128),
                                                           nullable=True)
    client_created_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)
