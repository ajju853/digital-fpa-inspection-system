"""Operator Skill Matrix / ILUO routes (Module 2).

RBAC (backend-enforced; UI hiding is only clarity):
- skills:read   — matrix + export. Inspector/QE/QM/Admin (Admin
  view-only). Store Receiver has no skill surface.
- skills:check  — verdict + ranked backups, temp sign-off request.
  Inspector/QE/QM.
- skills:manage — certify/revoke, evidence upload, overrides,
  expiry-alert run. QE + QM only (Administrator never gets this
  grant and the routes role-check QE/QM as a second wall).
- Policy PUT is QM only (skills:manage + QUALITY_MANAGER role).
Four-eyes (assessor/approver/uploader != operator) is enforced in
skill_service and by DB CHECK constraints.
"""
import hashlib
import io
import os
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile
from pydantic import Field, field_validator
from sqlalchemy.orm import Session

from . import models, schemas, skill_service as svc
from .config import get_settings
from .database import get_db
from .deps import ApiError, require_permission, user_permissions
from .routers_master import storage_path
from .security import safe_download_filename
from .services import audit
from .skill_models import SkillCertification
from .upload_validation import InvalidUploadError, validate_pdf_bytes

router = APIRouter(tags=["skills"])
settings = get_settings()

QE_QM = ("QUALITY_ENGINEER", "QUALITY_MANAGER")


def _role_codes(user) -> set[str]:
    return {r.code for r in user.roles}


def _require_qe_qm(user) -> None:
    if not (_role_codes(user) & set(QE_QM)):
        raise ApiError(
            403, "FORBIDDEN",
            "Skill certification/override decisions are QE/QM only; "
            "Administrator is view-only on quality decisions.")


def _get_user(db: Session, user_id: uuid.UUID) -> models.User:
    user = db.query(models.User).filter_by(id=user_id).first()
    if user is None or not user.is_active:
        raise ApiError(404, "NOT_FOUND", "Operator not found or inactive")
    return user


def _get_machine(db: Session, machine_id: uuid.UUID) -> models.Machine:
    machine = (db.query(models.Machine)
               .filter(models.Machine.id == machine_id,
                       models.Machine.deleted_at.is_(None)).first())
    if machine is None or not machine.is_active:
        raise ApiError(404, "NOT_FOUND", "Machine not found or inactive")
    return machine


class CertificationPut(schemas.RequestModel):
    user_id: uuid.UUID
    machine_id: uuid.UUID
    level: str = Field(pattern=r"^(0|I|L|U|O)$")
    status: str = Field(default="ACTIVE", pattern=r"^(ACTIVE|REVOKED)$")
    certified_at: datetime | None = None
    expires_at: datetime | None = None


class OverridePost(schemas.RequestModel):
    user_id: uuid.UUID
    machine_id: uuid.UUID
    inspection_id: uuid.UUID | None = None
    reason: str = Field(min_length=3, max_length=2000)
    valid_until: datetime | None = None
    hours: float | None = Field(default=None, gt=0, le=12)

    @field_validator("reason", mode="before")
    @classmethod
    def _reason_text(cls, value):
        return str(value or "").strip()


class OverrideRequestPost(schemas.RequestModel):
    machine_id: uuid.UUID
    inspection_id: uuid.UUID | None = None
    reason: str = Field(min_length=3, max_length=2000)

    @field_validator("reason", mode="before")
    @classmethod
    def _reason_text(cls, value):
        return str(value or "").strip()


class PolicyPut(schemas.RequestModel):
    enforcement_mode: str | None = Field(
        default=None, pattern=r"^(WARN|BLOCK)$")
    min_independent_level: str | None = Field(
        default=None, pattern=r"^(0|I|L|U|O)$")
    expiry_warn_days: int | None = Field(default=None, ge=0, le=365)
    default_validity_months: int | None = Field(
        default=None, ge=1, le=120)


@router.get("/skills/matrix", response_model=dict)
def get_matrix(user: models.User = Depends(
        require_permission("skills:read")),
        db: Session = Depends(get_db)):
    matrix = svc.matrix_out(db)
    db.commit()  # persist DEMO policy row on first read
    return matrix


@router.get("/skills/check", response_model=dict)
def check_skill(user_id: uuid.UUID, machine_id: uuid.UUID,
                inspection_id: uuid.UUID | None = None,
                user: models.User = Depends(
                    require_permission("skills:check")),
                db: Session = Depends(get_db)):
    # An inspector may check themself (mobile skill-check); checking
    # someone else needs the matrix read grant (QE/QM/Admin view).
    if user_id != user.id and "skills:read" not in user_permissions(user):
        raise ApiError(403, "FORBIDDEN",
                       "You may only check your own skill level.")
    operator = _get_user(db, user_id)
    machine = _get_machine(db, machine_id)
    result = svc.evaluate_operator_skill(
        db, operator.id, machine.id, inspection_id=inspection_id)
    result.update({
        "user_id": str(operator.id),
        "operator_name": operator.full_name,
        "machine_id": str(machine.id), "machine_code": machine.code,
        "machine_name": machine.name,
        "policy": svc.policy_out(svc.ensure_policy(db)),
    })
    db.commit()
    return result


@router.put("/skills/certifications", response_model=dict)
def put_certification(body: CertificationPut,
                      user: models.User = Depends(
                          require_permission("skills:manage")),
                      db: Session = Depends(get_db)):
    _require_qe_qm(user)
    _get_user(db, body.user_id)
    _get_machine(db, body.machine_id)
    cert = svc.certify(db, user, body.user_id, body.machine_id,
                       body.level, certified_at=body.certified_at,
                       expires_at=body.expires_at, status=body.status)
    db.commit()
    db.refresh(cert)
    return svc.cert_out(cert, svc.ensure_policy(db))


@router.post("/skills/certifications/{certification_id}/evidence",
             response_model=dict)
def upload_evidence(certification_id: uuid.UUID,
                    file: UploadFile = File(...),
                    user: models.User = Depends(
                        require_permission("skills:manage")),
                    db: Session = Depends(get_db)):
    """Evidence PDF (assessment sheet) for one certification.
    Magic-byte + structural validation via validate_pdf_bytes —
    the declared content type/filename are never trusted."""
    _require_qe_qm(user)
    cert = (db.query(SkillCertification)
            .filter_by(id=certification_id).first())
    if cert is None:
        raise ApiError(404, "NOT_FOUND", "Certification not found")
    if cert.user_id == user.id:
        raise ApiError(
            403, "FOUR_EYES_VIOLATION",
            "Four-eyes: an operator cannot upload their own skill "
            "evidence; a QE/QM assessor is required.")
    content = file.file.read(settings.max_photo_bytes + 1)
    if len(content) > settings.max_photo_bytes:
        raise ApiError(422, "VALIDATION_ERROR",
                       "Evidence file too large (max 10 MB)",
                       {"fields": {"file": ["exceeds max size"]}})
    if not content:
        raise ApiError(422, "VALIDATION_ERROR",
                       "Evidence file is empty",
                       {"fields": {"file": ["empty"]}})
    if file.content_type != "application/pdf":
        raise ApiError(422, "VALIDATION_ERROR",
                       "Only PDF evidence allowed",
                       {"fields": {"file": ["invalid content type"]}})
    try:
        validate_pdf_bytes(content)
    except InvalidUploadError as exc:
        raise ApiError(422, "VALIDATION_ERROR", str(exc),
                       {"fields": {"file": ["invalid file content"]}})
    digest = hashlib.sha256(content).hexdigest()
    object_key = (f"skills/{cert.id}/evidence-"
                  f"{uuid.uuid4()}.pdf")
    with open(storage_path(object_key), "wb") as fh:
        fh.write(content)
    before = {"evidence_storage_key": cert.evidence_storage_key}
    cert.evidence_storage_key = object_key
    db.flush()
    audit(db, user, "SKILL_EVIDENCE_UPLOADED", "skill_certification",
          cert.id, before=before,
          after={"evidence_storage_key": object_key,
                 "sha256": digest, "size_bytes": len(content),
                 "file_name": safe_download_filename(
                     file.filename, "evidence.pdf")})
    db.commit()
    db.refresh(cert)
    return svc.cert_out(cert, svc.ensure_policy(db))


@router.post("/skills/overrides", response_model=dict, status_code=201)
def post_override(body: OverridePost,
                  user: models.User = Depends(
                      require_permission("skills:manage")),
                  db: Session = Depends(get_db)):
    _require_qe_qm(user)
    _get_user(db, body.user_id)
    _get_machine(db, body.machine_id)
    if body.inspection_id is not None and db.query(
            models.Inspection.id).filter_by(
                id=body.inspection_id).first() is None:
        raise ApiError(404, "NOT_FOUND", "Inspection not found")
    override = svc.create_override(
        db, user, body.user_id, body.machine_id, body.reason,
        valid_until=body.valid_until, hours=body.hours,
        inspection_id=body.inspection_id)
    db.commit()
    db.refresh(override)
    return svc.override_out(override)


@router.post("/skills/overrides/request", response_model=dict)
def post_override_request(body: OverrideRequestPost,
                          user: models.User = Depends(
                              require_permission("skills:check")),
                          db: Session = Depends(get_db)):
    """Mobile 'Request QE Temp Sign-off': notifies QE, creates no
    override (approval remains a QE/QM decision)."""
    machine = _get_machine(db, body.machine_id)
    result = svc.request_override(db, user, machine, body.reason,
                                  inspection_id=body.inspection_id)
    db.commit()
    return result


@router.put("/skills/policy", response_model=dict)
def put_policy(body: PolicyPut,
               user: models.User = Depends(
                   require_permission("skills:manage")),
               db: Session = Depends(get_db)):
    if "QUALITY_MANAGER" not in _role_codes(user):
        raise ApiError(
            403, "FORBIDDEN",
            "Skill policy (WARN/BLOCK) is Quality Manager only; "
            "QE certifies operators, QM owns the policy.")
    values = {k: v for k, v in body.model_dump().items()
              if v is not None}
    policy = svc.update_policy(db, user, values)
    db.commit()
    db.refresh(policy)
    return svc.policy_out(policy)


@router.post("/skills/expiry-alerts/run", response_model=dict)
def run_expiry_alerts(user: models.User = Depends(
        require_permission("skills:manage")),
        db: Session = Depends(get_db)):
    """Daily-IST job trigger (same pattern as gauge reminders:
    operations cron calls this once a day IST; dedupe keys make
    re-runs harmless)."""
    _require_qe_qm(user)
    result = svc.run_skill_expiry_alerts(db, actor=user)
    db.commit()
    return result


@router.get("/skills/export",
            responses={200: {"description": "Skill matrix Excel/PDF file",
                             "content": {"application/octet-stream": {
                                 "schema": {"type": "string",
                                            "format": "binary"}}}}})
def export_matrix(format: str = Query(default="excel",
                                      pattern=r"^(excel|pdf)$"),
                  user: models.User = Depends(
                      require_permission("skills:read")),
                  db: Session = Depends(get_db)):
    matrix = svc.matrix_out(db)
    db.commit()
    stamp = matrix["generated_at_ist"][:10]
    if format == "excel":
        content = _export_excel(matrix)
        return Response(
            content=content,
            media_type=("application/vnd.openxmlformats-officedocument"
                        ".spreadsheetml.sheet"),
            headers={"Content-Disposition":
                     f'attachment; filename="skill-matrix-{stamp}.xlsx"'})
    content = _export_pdf(matrix)
    return Response(
        content=content, media_type="application/pdf",
        headers={"Content-Disposition":
                 f'attachment; filename="skill-matrix-{stamp}.pdf"'})


def _cell_map(matrix: dict) -> dict:
    return {(c["user_id"], c["machine_id"]): c
            for c in matrix["cells"]}


def _export_excel(matrix: dict) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = "Skill Matrix"
    policy = matrix["policy"]
    ws.append([f"Operator Skill Matrix (ILUO) — "
               f"{matrix['generated_at_ist']} IST"
               + (" — DEMO policy (unconfirmed)"
                  if policy["is_demo"] else "")])
    ws.append([f"Enforcement: {policy['enforcement_mode']} · "
               f"Minimum independent level: "
               f"{policy['min_independent_level']} · "
               f"Single-point-risk machines (<2 U/O): "
               f"{matrix['single_point_risk']['count']}"])
    ws.append(["Operator"] + [m["code"] for m in matrix["machines"]])
    for cell in ws[3]:
        cell.font = Font(bold=True)
    fills = {"O": "16A34A", "U": "4ADE80", "L": "FBBF24",
             "I": "FCEBEC", "0": "E5E9F2"}
    cells = _cell_map(matrix)
    for op in matrix["operators"]:
        row = [op["full_name"]]
        for machine in matrix["machines"]:
            cell = cells[(op["user_id"], machine["machine_id"])]
            label = cell["level"]
            if "EXPIRED" in cell["flags"]:
                label += " (EXPIRED)"
            elif "EXPIRING_SOON" in cell["flags"]:
                label += " (!)"
            elif "REVOKED" in cell["flags"]:
                label += " (REVOKED)"
            row.append(label)
        ws.append(row)
        for idx, machine in enumerate(matrix["machines"], start=2):
            cell = cells[(op["user_id"], machine["machine_id"])]
            ws.cell(row=ws.max_row, column=idx).fill = PatternFill(
                "solid", fgColor=fills.get(cell["level"], "FFFFFF"))
    ws.column_dimensions["A"].width = 28
    for idx in range(2, len(matrix["machines"]) + 2):
        ws.column_dimensions[get_column_letter(idx)].width = 13
    ws.freeze_panes = "B4"

    risk = wb.create_sheet("Single-Point Risk")
    risk.append(["Machine", "Name", "Active U/O operators"])
    for item in matrix["single_point_risk"]["machines"]:
        risk.append([item["code"], item["name"],
                     item["qualified_uo_count"]])
    if not matrix["single_point_risk"]["machines"]:
        risk.append(["No Data — no machine below 2 U/O operators"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _export_pdf(matrix: dict) -> bytes:
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    page = landscape(A4)
    pdf = canvas.Canvas(buf, pagesize=page)
    width, height = page
    policy = matrix["policy"]
    y = height - 14 * mm

    def line(text, size=9, bold=False, dy=5 * mm):
        nonlocal y
        if y < 14 * mm:
            pdf.showPage()
            y = height - 14 * mm
        pdf.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        pdf.drawString(12 * mm, y, str(text)[:170])
        y -= dy

    line("Operator Skill Matrix (ILUO)", 15, bold=True, dy=7 * mm)
    line(f"Generated {matrix['generated_at_ist']} IST · Enforcement "
         f"{policy['enforcement_mode']} · Minimum level "
         f"{policy['min_independent_level']}"
         + (" · DEMO policy (unconfirmed)" if policy["is_demo"]
            else ""))
    line(f"Single-point-risk machines (<2 active U/O): "
         f"{matrix['single_point_risk']['count']}", bold=True)
    for item in matrix["single_point_risk"]["machines"]:
        line(f"  {item['code']} — {item['name']}: "
             f"{item['qualified_uo_count']} U/O operator(s)")
    y -= 3 * mm
    line("Certifications (missing row = level 0 / Unassigned = "
         "No Data)", 11, bold=True, dy=6 * mm)
    cells = _cell_map(matrix)
    machine_code = {m["machine_id"]: m["code"]
                    for m in matrix["machines"]}
    any_record = False
    for op in matrix["operators"]:
        for machine in matrix["machines"]:
            cell = cells[(op["user_id"], machine["machine_id"])]
            if not cell["has_record"]:
                continue
            any_record = True
            flags = (f" [{', '.join(cell['flags'])}]"
                     if cell["flags"] else "")
            line(f"{op['full_name']} · "
                 f"{machine_code[machine['machine_id']]} · "
                 f"Level {cell['level']} · expires "
                 f"{(cell['expires_at'] or 'No Data')[:10]}{flags}")
    if not any_record:
        line("No Data — no certifications recorded yet.")
    pdf.showPage()
    pdf.save()
    return buf.getvalue()
