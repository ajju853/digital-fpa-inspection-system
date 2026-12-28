"""Multi-language checkpoint translations + voice remarks.

Endpoints (all under settings.api_prefix, i.e. /api/v1):
  GET  /i18n/languages
  GET  /i18n/checkpoint-translations?language=hi
  PUT  /i18n/checkpoint-translations/{checkpoint_id}/{language}
  POST /inspections/{inspection_id}/voice-remarks
  GET  /inspections/{inspection_id}/voice-remarks
  PATCH /inspections/{inspection_id}/voice-remarks/{remark_id}

Permissions reuse the existing registry (no new permission codes, so no
seed/role migration is needed):
  - read translations / voice remarks: any authenticated user for
    translations (display data); voice remarks additionally require
    inspections:read + object-level visibility (owner, or reviewer /
    review-queue roles — same rule as routers_inspections._visible).
  - manage translations: templates:manage (QM only; QE/Admin view).
  - create/edit voice remarks: inspections:update + inspection owner
    only + inspection still DRAFT (submitted records are immutable,
    same rule as checkpoint edits).

Invariants:
  - Translations are display-only, keyed by canonical checkpoint; they
    are never written into inspection records or snapshots.
  - A voice-remark transcript is stored verbatim as the inspector
    reviewed it. It is never translated or altered server-side.
  - Transcript-only storage: audio fields are rejected (extra=forbid)
    and audio_stored is always False until the company enables the
    ``voice.audio_storage_enabled`` setting and approves a capture path
    (docs/VOICE-REMARKS-RESEARCH.md). No audio leaves the device via
    this API.
"""
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from . import models
from .database import get_db
from .deps import ApiError, get_current_user, require_permission, user_permissions
from .i18n_models import (DEFAULT_LANGUAGE, SUPPORTED_LANGUAGES,
                          CheckpointTranslation, VoiceRemark)
from .schemas import RequestModel, utc_iso
from .serializers import get_setting
from .services import audit

router = APIRouter(tags=["i18n-voice-remarks"])

MAX_TRANSCRIPT_CHARS = 4000
AUDIO_POLICY_SETTING = "voice.audio_storage_enabled"


# ---------------- schemas (local, extra=forbid via RequestModel) ----
class CheckpointTranslationUpsert(RequestModel):
    label: str = Field(min_length=1, max_length=255)
    instruction: str | None = Field(default=None, max_length=4000)
    acceptance_criteria: str | None = Field(default=None, max_length=4000)
    # Quality team marks wording reviewed; illustrative text stays False.
    is_reviewed: bool = False

    @field_validator("label")
    @classmethod
    def _label_nonblank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("label must not be blank")
        return v


class VoiceRemarkCreate(RequestModel):
    checkpoint_id: uuid.UUID
    transcript: str = Field(min_length=1, max_length=MAX_TRANSCRIPT_CHARS)
    language_code: str = Field(min_length=2, max_length=5)
    source: str = "VOICE"
    client_mutation_id: str | None = Field(default=None, max_length=128)
    client_created_at: datetime | None = None

    @field_validator("transcript")
    @classmethod
    def _transcript_nonblank(cls, v: str) -> str:
        # Validate only; the stored value is the exact string sent
        # (never stripped/translated/rewritten server-side).
        if not v.strip():
            raise ValueError("transcript must not be blank")
        return v

    @field_validator("source")
    @classmethod
    def _source_known(cls, v: str) -> str:
        if v not in ("VOICE", "MANUAL"):
            raise ValueError("source must be VOICE or MANUAL")
        return v


class VoiceRemarkPatch(RequestModel):
    transcript: str = Field(min_length=1, max_length=MAX_TRANSCRIPT_CHARS)
    language_code: str | None = Field(default=None, min_length=2, max_length=5)

    @field_validator("transcript")
    @classmethod
    def _transcript_nonblank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("transcript must not be blank")
        return v


class LanguageOut(BaseModel):
    code: str
    name: str
    native_name: str


class LanguagesOut(BaseModel):
    default_language: str
    languages: list[LanguageOut]
    voice: dict


class CheckpointTranslationOut(BaseModel):
    checkpoint_id: str
    checkpoint_code: str
    language: str
    label: str | None = None
    instruction: str | None = None
    acceptance_criteria: str | None = None
    is_reviewed: bool = False
    has_translation: bool = False
    english_label: str | None = None
    updated_at: str | None = None


class CheckpointTranslationsOut(BaseModel):
    language: str
    default_language: str
    data: list[CheckpointTranslationOut]


class VoiceRemarkOut(BaseModel):
    id: str
    inspection_id: str
    checkpoint_id: str
    checkpoint_code: str | None = None
    inspector_id: str
    transcript: str
    language_code: str
    source: str
    audio_stored: bool = False
    client_mutation_id: str | None = None
    client_created_at: str | None = None
    created_at: str | None = None
    updated_at: str | None = None


class VoiceRemarksOut(BaseModel):
    data: list[VoiceRemarkOut]


# ---------------- helpers -------------------------------------------
def _require_language(language: str) -> str:
    code = (language or "").strip().lower()
    if code not in SUPPORTED_LANGUAGES:
        raise ApiError(422, "VALIDATION_ERROR",
                       f"Unsupported language '{language}'",
                       {"fields": {"language": [
                           f"must be one of {', '.join(SUPPORTED_LANGUAGES)}"]}})
    return code


def _audio_storage_enabled(db: Session) -> bool:
    # Company policy flag; absent setting = transcript-only (default).
    return bool(get_setting(db, AUDIO_POLICY_SETTING, False))


def _translation_out(cp: models.Checkpoint, language: str,
                     row: CheckpointTranslation | None,
                     english_label: str | None) -> dict:
    return {
        "checkpoint_id": str(cp.id),
        "checkpoint_code": cp.code,
        "language": language,
        # Display text for the requested language, or None -> client
        # falls back to the canonical (English) label.
        "label": row.label if row else None,
        "instruction": row.instruction if row else None,
        "acceptance_criteria": row.acceptance_criteria if row else None,
        "is_reviewed": bool(row.is_reviewed) if row else False,
        "has_translation": row is not None,
        "english_label": english_label,
        "updated_at": utc_iso(row.updated_at) if row else None,
    }


def _english_labels(db: Session) -> dict[uuid.UUID, str]:
    """Canonical (English) label per checkpoint from a published template
    version, for fallback display. Latest published version wins."""
    rows = (db.query(models.CheckpointVersion.checkpoint_id,
                     models.CheckpointVersion.label)
            .join(models.InspectionTemplateVersion,
                  models.CheckpointVersion.template_version_id
                  == models.InspectionTemplateVersion.id)
            .filter(models.InspectionTemplateVersion.status == "PUBLISHED")
            .order_by(models.InspectionTemplateVersion.version_number)
            .all())
    labels: dict[uuid.UUID, str] = {}
    for checkpoint_id, label in rows:
        labels[checkpoint_id] = label
    return labels


def _voice_remark_out(db: Session, row: VoiceRemark,
                      checkpoint_code: str | None = None) -> dict:
    if checkpoint_code is None:
        cp = db.query(models.Checkpoint).filter_by(id=row.checkpoint_id).first()
        checkpoint_code = cp.code if cp else None
    return {
        "id": str(row.id),
        "inspection_id": str(row.inspection_id),
        "checkpoint_id": str(row.checkpoint_id),
        "checkpoint_code": checkpoint_code,
        "inspector_id": str(row.inspector_id),
        "transcript": row.transcript,
        "language_code": row.language_code,
        "source": row.source,
        "audio_stored": bool(row.audio_stored),
        "client_mutation_id": row.client_mutation_id,
        "client_created_at": utc_iso(row.client_created_at),
        "created_at": utc_iso(row.created_at),
        "updated_at": utc_iso(row.updated_at),
    }


def _get_inspection(db: Session, inspection_id: uuid.UUID) -> models.Inspection:
    insp = db.query(models.Inspection).filter_by(id=inspection_id).first()
    if not insp:
        raise ApiError(404, "NOT_FOUND", "Inspection not found")
    return insp


def _visible(user: models.User, insp: models.Inspection) -> bool:
    # Mirrors routers_inspections._visible (owner, or review queue).
    perms = user_permissions(user)
    if "inspections:review" in perms or "review_queue:read" in perms:
        return True
    return insp.inspector_id == user.id


def _get_visible_inspection(db, user, inspection_id) -> models.Inspection:
    insp = _get_inspection(db, inspection_id)
    if not _visible(user, insp):
        # 404, not 403: do not leak existence to other inspectors.
        raise ApiError(404, "NOT_FOUND", "Inspection not found")
    return insp


def _get_editable_inspection(db, user, inspection_id) -> models.Inspection:
    insp = _get_visible_inspection(db, user, inspection_id)
    if insp.inspector_id != user.id:
        raise ApiError(403, "FORBIDDEN",
                       "Only the owner can edit this inspection")
    if insp.status != "DRAFT":
        raise ApiError(409, "INVALID_STATE_TRANSITION",
                       f"Inspection is {insp.status}; submitted records "
                       "are immutable — use revision flow")
    return insp


# ---------------- languages & checkpoint translations ---------------
@router.get("/i18n/languages", response_model=LanguagesOut)
def list_languages(user: models.User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    return {
        "default_language": DEFAULT_LANGUAGE,
        "languages": [
            {"code": "en", "name": "English", "native_name": "English"},
            {"code": "hi", "name": "Hindi", "native_name": "हिन्दी"},
            {"code": "mr", "name": "Marathi", "native_name": "मराठी"},
        ],
        "voice": {
            "audio_storage_enabled": _audio_storage_enabled(db),
            "transcript_only": not _audio_storage_enabled(db),
        },
    }


@router.get("/i18n/checkpoint-translations",
            response_model=CheckpointTranslationsOut)
def list_checkpoint_translations(
        language: str = Query(DEFAULT_LANGUAGE),
        user: models.User = Depends(get_current_user),
        db: Session = Depends(get_db)):
    code = _require_language(language)
    checkpoints = (db.query(models.Checkpoint)
                   .filter(models.Checkpoint.is_active.is_(True))
                   .order_by(models.Checkpoint.code).all())
    rows = {}
    if code != DEFAULT_LANGUAGE:
        rows = {r.checkpoint_id: r for r in
                db.query(CheckpointTranslation)
                .filter_by(language_code=code).all()}
    english = _english_labels(db)
    return {
        "language": code,
        "default_language": DEFAULT_LANGUAGE,
        "data": [_translation_out(cp, code, rows.get(cp.id),
                                  english.get(cp.id))
                 for cp in checkpoints],
    }


@router.put("/i18n/checkpoint-translations/{checkpoint_id}/{language}",
            response_model=CheckpointTranslationOut)
def upsert_checkpoint_translation(
        checkpoint_id: uuid.UUID, language: str,
        body: CheckpointTranslationUpsert,
        user: models.User = Depends(require_permission("templates:manage")),
        db: Session = Depends(get_db)):
    code = _require_language(language)
    if code == DEFAULT_LANGUAGE:
        raise ApiError(422, "VALIDATION_ERROR",
                       "English is the canonical checkpoint text; edit it "
                       "via the inspection template, not translations",
                       {"fields": {"language": ["en is canonical"]}})
    cp = db.query(models.Checkpoint).filter_by(id=checkpoint_id).first()
    if not cp:
        raise ApiError(404, "NOT_FOUND", "Checkpoint not found")
    row = (db.query(CheckpointTranslation)
           .filter_by(checkpoint_id=cp.id, language_code=code).first())
    before = ({"label": row.label, "is_reviewed": row.is_reviewed}
              if row else None)
    if row is None:
        row = CheckpointTranslation(checkpoint_id=cp.id, language_code=code)
        db.add(row)
    row.label = body.label
    row.instruction = body.instruction
    row.acceptance_criteria = body.acceptance_criteria
    row.is_reviewed = body.is_reviewed
    row.updated_by = user.id
    db.flush()
    audit(db, user, "CHECKPOINT_TRANSLATION_UPSERTED", "checkpoint", cp.id,
          before=before,
          after={"language": code, "label": row.label,
                 "is_reviewed": row.is_reviewed})
    db.commit()
    db.refresh(row)
    return _translation_out(cp, code, row, _english_labels(db).get(cp.id))


# ---------------- voice remarks -------------------------------------
@router.post("/inspections/{inspection_id}/voice-remarks", status_code=201,
             response_model=VoiceRemarkOut)
def create_voice_remark(
        inspection_id: uuid.UUID, body: VoiceRemarkCreate,
        response: Response,
        user: models.User = Depends(require_permission("inspections:update")),
        db: Session = Depends(get_db)):
    language = _require_language(body.language_code)
    insp = _get_visible_inspection(db, user, inspection_id)
    # Idempotent replay BEFORE the editable (owner + DRAFT) gate: an
    # offline-queue retry of a remark that already landed must return
    # the original record even if the inspection has since been
    # submitted (response-lost window), not a 409 that makes the queue
    # report a conflict for a saved remark. Scoped to this inspector,
    # so no other user's remark can be replayed or leaked.
    if body.client_mutation_id:
        existing = (db.query(VoiceRemark)
                    .filter_by(inspector_id=user.id,
                               client_mutation_id=body.client_mutation_id)
                    .first())
        if existing:
            if (existing.inspection_id != insp.id
                    or existing.checkpoint_id != body.checkpoint_id
                    or existing.transcript != body.transcript
                    or existing.language_code != language
                    or existing.source != body.source):
                raise ApiError(422, "IDEMPOTENCY_KEY_REUSE",
                               "client_mutation_id already used with a "
                               "different payload")
            response.status_code = 200
            return _voice_remark_out(db, existing)
    insp = _get_editable_inspection(db, user, inspection_id)
    # Checkpoint must be part of this inspection (object-level link);
    # a checkpoint from another template/inspection is rejected.
    link = (db.query(models.InspectionCheckpoint)
            .filter_by(inspection_id=insp.id,
                       checkpoint_id=body.checkpoint_id).first())
    if not link:
        raise ApiError(422, "VALIDATION_ERROR",
                       "Checkpoint is not part of this inspection",
                       {"fields": {"checkpoint_id": ["not in inspection"]}})
    row = VoiceRemark(
        inspection_id=insp.id, checkpoint_id=body.checkpoint_id,
        inspector_id=user.id, transcript=body.transcript,
        language_code=language, source=body.source,
        audio_stored=False, audio_object_key=None,
        client_mutation_id=body.client_mutation_id,
        client_created_at=body.client_created_at)
    db.add(row)
    db.flush()
    audit(db, user, "VOICE_REMARK_CREATED", "inspection", insp.id,
          after={"voice_remark_id": str(row.id),
                 "checkpoint_id": str(body.checkpoint_id),
                 "language_code": language, "source": body.source,
                 "audio_stored": False})
    db.commit()
    db.refresh(row)
    response.headers["Location"] = (
        f"/api/v1/inspections/{insp.id}/voice-remarks/{row.id}")
    return _voice_remark_out(db, row)


@router.get("/inspections/{inspection_id}/voice-remarks",
            response_model=VoiceRemarksOut)
def list_voice_remarks(
        inspection_id: uuid.UUID,
        checkpoint_id: uuid.UUID | None = None,
        user: models.User = Depends(require_permission("inspections:read")),
        db: Session = Depends(get_db)):
    insp = _get_visible_inspection(db, user, inspection_id)
    q = (db.query(VoiceRemark, models.Checkpoint.code)
         .join(models.Checkpoint,
               VoiceRemark.checkpoint_id == models.Checkpoint.id)
         .filter(VoiceRemark.inspection_id == insp.id))
    if checkpoint_id is not None:
        q = q.filter(VoiceRemark.checkpoint_id == checkpoint_id)
    rows = q.order_by(VoiceRemark.created_at, VoiceRemark.id).all()
    return {"data": [_voice_remark_out(db, row, code) for row, code in rows]}


@router.patch("/inspections/{inspection_id}/voice-remarks/{remark_id}",
              response_model=VoiceRemarkOut)
def patch_voice_remark(
        inspection_id: uuid.UUID, remark_id: uuid.UUID,
        body: VoiceRemarkPatch,
        user: models.User = Depends(require_permission("inspections:update")),
        db: Session = Depends(get_db)):
    insp = _get_editable_inspection(db, user, inspection_id)
    row = (db.query(VoiceRemark)
           .filter_by(id=remark_id, inspection_id=insp.id).first())
    if not row:
        raise ApiError(404, "NOT_FOUND", "Voice remark not found")
    if row.inspector_id != user.id:
        raise ApiError(403, "FORBIDDEN",
                       "Only the remark author can edit it")
    # Inspector correction only — stored verbatim, never translated.
    row.transcript = body.transcript
    if body.language_code is not None:
        row.language_code = _require_language(body.language_code)
    db.flush()
    audit(db, user, "VOICE_REMARK_UPDATED", "inspection", insp.id,
          after={"voice_remark_id": str(row.id),
                 "language_code": row.language_code})
    db.commit()
    db.refresh(row)
    return _voice_remark_out(db, row)
