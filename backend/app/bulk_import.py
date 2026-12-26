"""Bulk import service: Excel templates, preview validation, commit.

Flow: GET template -> POST preview (validate, store parsed rows on an
ImportJob) -> POST commit (apply previewed rows in one transaction).
Preview never writes master data; commit never re-reads the file, so the
rows an admin reviewed are exactly the rows applied. Invalid, duplicate
(in-file) and — in create_only mode — already-existing rows are skipped
at commit, never silently merged.
"""
import hashlib
import io
import re
import uuid
from datetime import datetime, timezone

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import func
from sqlalchemy.orm import Session

from . import models
from .bulk_import_models import ImportJob, MachineDetails, PartDetails
from .deps import ApiError
from .services import audit

MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_ROWS = 5000
XLSX_MAGIC = b"PK\x03\x04"  # zip container; .xlsx is OOXML zip

ENTITY_PERMISSION = {
    "machines": "machines:manage",
    "parts": "parts:manage",
    "checkpoints": "templates:manage",
}

# columns: (header, required, max_length or None)
ENTITY_COLUMNS = {
    "machines": [
        ("machine_code", True, 32), ("machine_name", True, 128),
        ("production_area", True, 128), ("machine_type", False, 128),
        ("location", False, 255), ("description", False, None),
        ("active_status", False, 16),
    ],
    "parts": [
        ("part_number", True, 64), ("part_description", True, 255),
        ("revision", False, 32), ("product_category", False, 128),
        ("customer_reference", False, 255), ("active_status", False, 16),
    ],
    "checkpoints": [
        ("checkpoint_code", True, 16), ("checkpoint_name", True, 255),
        ("description", False, None), ("inspection_category", False, 128),
        ("sequence_number", True, None), ("mandatory", False, 16),
        ("photo_required", False, 16), ("active_status", False, 16),
    ],
}
KEY_FIELD = {"machines": "machine_code", "parts": "part_number",
             "checkpoints": "checkpoint_code"}

_EXAMPLES = {
    "machines": ["DEMO-MLD-99", "DEMO example machine — delete this row",
                 "MOULDING", "Injection moulding", "Bay 1",
                 "Example only", "ACTIVE"],
    "parts": ["DEMO-PART-001", "DEMO example part — delete this row", "A",
              "Example category", "Example customer ref", "ACTIVE"],
    "checkpoints": ["DEMO-CP-99", "DEMO example checkpoint — delete this row",
                    "Example only", "Visual", 99, "YES", "NO", "ACTIVE"],
}

_TRUE = {"true", "yes", "y", "1", "active"}
_FALSE = {"false", "no", "n", "0", "inactive"}
_CODE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]*$")


def _now():
    return datetime.now(timezone.utc)


# ---------------- templates ----------------
def build_template(db: Session, entity: str) -> bytes:
    columns = ENTITY_COLUMNS[entity]
    wb = Workbook()
    ws = wb.active
    ws.title = entity.capitalize()
    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill("solid", fgColor="1F4E79")
    for idx, (name, _req, _max) in enumerate(columns, start=1):
        cell = ws.cell(row=1, column=idx, value=name)
        cell.font = header_font
        cell.fill = header_fill
        ws.column_dimensions[get_column_letter(idx)].width = max(16, len(name) + 6)
    ws.freeze_panes = "A2"
    for idx, value in enumerate(_EXAMPLES[entity], start=1):
        cell = ws.cell(row=2, column=idx, value=value)
        cell.font = Font(italic=True, color="808080")

    info = wb.create_sheet("Instructions")
    lines = [
        f"FPA bulk import template: {entity}",
        "",
        "1. Fill one row per record under the header row. Do not rename headers.",
        "2. Delete the grey DEMO example row before uploading (DEMO rows are rejected).",
        "3. Upload via Preview first; review valid/invalid/duplicate/existing rows, then Commit.",
        "4. Formula cells are rejected — paste values only.",
        "5. active_status / mandatory / photo_required accept ACTIVE/INACTIVE, YES/NO, TRUE/FALSE, 1/0.",
        "",
        "Columns (* = required):",
    ]
    for name, required, max_len in columns:
        lines.append(f"  {'*' if required else ' '} {name}"
                     + (f" (max {max_len} chars)" if max_len else ""))
    if entity == "machines":
        areas = db.query(models.ProductionArea).order_by(
            models.ProductionArea.sort_order).all()
        lines += ["", "production_area must match an existing area code or name:"]
        lines += [f"  {a.code} — {a.name}" for a in areas]
        lines += ["", "machine_type and location are stored as machine details.",
                  "New machines get an active QR code automatically.",
                  "create_or_update updates name/area/description/active/details of an existing machine_code."]
    elif entity == "parts":
        lines += ["", "part_description becomes the part name on create. On update",
                  "(create_or_update) the existing part name is NEVER overwritten;",
                  "only description, revision, active status and details change.",
                  "revision defaults to A when blank. A new revision becomes current."]
    else:
        lines += ["", "sequence_number must be unique (within the file and against",
                  "checkpoints not in the file). Changes land in the latest DRAFT",
                  "template version (one is created from the published version if",
                  "none exists) — publish it separately to go live.",
                  "A checkpoint used in inspections can never be deactivated by import."]
    for row, line in enumerate(lines, start=1):
        info.cell(row=row, column=1, value=line)
    info.column_dimensions["A"].width = 110
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ---------------- parsing ----------------
def _cell_text(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    text = str(value).strip()
    return text or None


def parse_upload(entity: str, file_name: str, content: bytes) -> list[dict]:
    """Validate the container and return raw rows [{row_number, data, errors}]."""
    if not (file_name or "").lower().endswith(".xlsx"):
        raise ApiError(422, "VALIDATION_ERROR", "Only .xlsx files are accepted",
                       {"fields": {"file": ["must be .xlsx"]}})
    if len(content) > MAX_FILE_BYTES:
        raise ApiError(422, "VALIDATION_ERROR", "File exceeds 5 MB limit",
                       {"fields": {"file": ["too large (max 5 MB)"]}})
    if not content.startswith(XLSX_MAGIC):
        raise ApiError(422, "VALIDATION_ERROR",
                       "File is not a valid .xlsx (zip) container",
                       {"fields": {"file": ["invalid xlsx content"]}})
    try:
        # data_only=False so formula cells are visible (data_type 'f') and
        # can be rejected instead of trusting cached values.
        wb = load_workbook(io.BytesIO(content), data_only=False)
    except Exception:
        raise ApiError(422, "VALIDATION_ERROR", "Could not parse .xlsx file",
                       {"fields": {"file": ["unparseable"]}})
    ws = None
    for sheet in wb.worksheets:
        if sheet.title.strip().lower() != "instructions":
            ws = sheet
            break
    if ws is None or ws.max_row < 1:
        raise ApiError(422, "VALIDATION_ERROR", "Workbook has no data sheet",
                       {"fields": {"file": ["empty"]}})

    headers = []
    for cell in ws[1]:
        headers.append((_cell_text(cell.value) or "").lower())
    while headers and not headers[-1]:
        headers.pop()
    expected = [c[0] for c in ENTITY_COLUMNS[entity]]
    missing = [c for c in expected if c not in headers]
    if missing:
        raise ApiError(422, "VALIDATION_ERROR",
                       f"Missing required columns: {', '.join(missing)}",
                       {"fields": {"columns": missing}})
    if len(set(headers)) != len(headers):
        raise ApiError(422, "VALIDATION_ERROR", "Duplicate column headers",
                       {"fields": {"columns": ["duplicate header"]}})
    col_index = {name: headers.index(name) for name in expected}

    rows = []
    for row_number in range(2, ws.max_row + 1):
        cells = ws[row_number]
        data, errors = {}, []
        blank = True
        for name in expected:
            idx = col_index[name]
            cell = cells[idx] if idx < len(cells) else None
            if cell is not None and cell.data_type == "f":
                errors.append(f"{name}: formula cells are not allowed")
                data[name] = None
                blank = False
                continue
            value = _cell_text(cell.value) if cell is not None else None
            data[name] = value
            if value is not None:
                blank = False
        if blank and not errors:
            continue
        rows.append({"row_number": row_number, "data": data, "errors": errors})
        if len(rows) > MAX_ROWS:
            raise ApiError(422, "VALIDATION_ERROR",
                           f"Too many rows (max {MAX_ROWS})",
                           {"fields": {"file": ["too many rows"]}})
    if not rows:
        raise ApiError(422, "VALIDATION_ERROR", "Sheet contains no data rows",
                       {"fields": {"file": ["empty sheet"]}})
    return rows


# ---------------- row validation ----------------
def _parse_bool(row, field, default):
    raw = row["data"].get(field)
    if raw is None:
        row["data"][field] = default
        return
    low = raw.strip().lower()
    if low in _TRUE:
        row["data"][field] = True
    elif low in _FALSE:
        row["data"][field] = False
    else:
        row["errors"].append(f"{field}: invalid value '{raw}'")
        row["data"][field] = default


def _validate_common(entity, row):
    data = row["data"]
    for name, required, max_len in ENTITY_COLUMNS[entity]:
        value = data.get(name)
        if required and (value is None or value == ""):
            row["errors"].append(f"{name}: required")
        elif value and max_len and len(str(value)) > max_len:
            row["errors"].append(f"{name}: exceeds {max_len} characters")
    key = data.get(KEY_FIELD[entity])
    if key:
        if key.upper().startswith("DEMO"):
            row["errors"].append(
                f"{KEY_FIELD[entity]}: DEMO example row must be deleted")
        elif not _CODE_RE.match(key):
            row["errors"].append(
                f"{KEY_FIELD[entity]}: invalid characters in code")
    # Formula-injection guard for values that later land in exports.
    for name, value in data.items():
        if isinstance(value, str) and value[:1] in ("=", "+", "@"):
            row["errors"].append(f"{name}: must not start with '{value[0]}'")


def _area_lookup(db):
    lookup = {}
    for area in db.query(models.ProductionArea).all():
        lookup[area.code.strip().lower()] = area
        lookup[area.name.strip().lower()] = area
    return lookup


def _draft_or_published_version(db):
    """Latest DRAFT template version (GLOBAL-FPA preferred), else latest
    PUBLISHED, else None. Used for checkpoint sequence/existing checks."""
    drafts = (db.query(models.InspectionTemplateVersion)
              .join(models.InspectionTemplate,
                    models.InspectionTemplate.id ==
                    models.InspectionTemplateVersion.template_id)
              .filter(models.InspectionTemplateVersion.status == "DRAFT")
              .order_by(models.InspectionTemplateVersion.created_at.desc())
              .all())
    for tv in drafts:
        if tv.template and tv.template.code == "GLOBAL-FPA":
            return tv
    if drafts:
        return drafts[0]
    return (db.query(models.InspectionTemplateVersion)
            .filter_by(status="PUBLISHED")
            .order_by(models.InspectionTemplateVersion.created_at.desc())
            .first())


def validate_rows(db: Session, entity: str, rows: list[dict]) -> list[dict]:
    """Annotate each row: status valid|invalid|duplicate|existing + errors."""
    key_field = KEY_FIELD[entity]
    areas = _area_lookup(db) if entity == "machines" else {}
    existing_machines = {}
    existing_parts = {}
    existing_checkpoints = {}
    used_checkpoint_ids = set()
    seq_owner = {}  # sort_order -> checkpoint code in current draft/published
    if entity == "machines":
        existing_machines = {m.code.upper(): m
                             for m in db.query(models.Machine).all()}
    elif entity == "parts":
        existing_parts = {p.part_number.upper(): p
                          for p in db.query(models.Part).all()}
    else:
        existing_checkpoints = {c.code.upper(): c
                                for c in db.query(models.Checkpoint).all()}
        used_checkpoint_ids = {
            cid for (cid,) in db.query(
                models.InspectionCheckpoint.checkpoint_id).distinct().all()}
        tv = _draft_or_published_version(db)
        if tv:
            for cv in tv.checkpoint_versions:
                if cv.checkpoint:
                    seq_owner[cv.sort_order] = cv.checkpoint.code.upper()

    file_keys = {((r["data"].get(key_field) or "").upper())
                 for r in rows if r["data"].get(key_field)}
    seen_keys, seen_seqs = set(), set()
    for row in rows:
        data = row["data"]
        _validate_common(entity, row)
        _parse_bool(row, "active_status", True)
        key = (data.get(key_field) or "").upper()
        if entity in ("machines", "checkpoints") and data.get(key_field):
            data[key_field] = key  # codes are stored uppercase

        if entity == "machines":
            area_raw = data.get("production_area")
            if area_raw:
                area = areas.get(area_raw.strip().lower())
                if area is None:
                    row["errors"].append(
                        f"production_area: unknown area '{area_raw}'")
                elif not area.is_active:
                    row["errors"].append(
                        f"production_area: area '{area.code}' is inactive")
                else:
                    data["area_id"] = str(area.id)
                    data["production_area"] = area.code
        elif entity == "checkpoints":
            _parse_bool(row, "mandatory", True)
            _parse_bool(row, "photo_required", False)
            seq_raw = data.get("sequence_number")
            if seq_raw is not None:
                try:
                    seq = int(float(seq_raw)) if "." in str(seq_raw) else int(seq_raw)
                    if str(seq) != str(seq_raw).strip() and float(seq_raw) != seq:
                        raise ValueError
                    if seq < 1 or seq > 9999:
                        row["errors"].append(
                            "sequence_number: must be between 1 and 9999")
                    data["sequence_number"] = seq
                except (ValueError, TypeError):
                    row["errors"].append(
                        f"sequence_number: not an integer '{seq_raw}'")
                    data["sequence_number"] = None
            seq = data.get("sequence_number")
            if isinstance(seq, int):
                if seq in seen_seqs:
                    row["errors"].append(
                        f"sequence_number: duplicate sequence {seq} in file")
                seen_seqs.add(seq)
                owner = seq_owner.get(seq)
                if owner and owner != key and owner not in file_keys:
                    row["errors"].append(
                        f"sequence_number: {seq} already used by checkpoint {owner}")
            cp = existing_checkpoints.get(key)
            if cp and data.get("active_status") is False \
                    and cp.id in used_checkpoint_ids:
                row["errors"].append(
                    "active_status: checkpoint is used in inspections and "
                    "cannot be deactivated by import")

        # duplicate within file (first occurrence wins)
        is_duplicate = bool(key) and key in seen_keys
        if key:
            seen_keys.add(key)
        if is_duplicate:
            row["errors"].append(f"{key_field}: duplicate in file")

        existing = None
        if entity == "machines":
            existing = existing_machines.get(key)
            if existing is not None and existing.deleted_at is not None:
                row["errors"].append(
                    "machine_code: a deleted machine with this code exists; "
                    "restore it manually instead of importing")
                existing = None
        elif entity == "parts":
            existing = existing_parts.get(key)
            if existing is not None and existing.deleted_at is not None:
                row["errors"].append(
                    "part_number: a deleted part with this number exists; "
                    "restore it manually instead of importing")
                existing = None
        else:
            existing = existing_checkpoints.get(key)

        if row["errors"]:
            row["status"] = "duplicate" if is_duplicate and len(row["errors"]) == 1 \
                else "invalid"
            if is_duplicate and row["status"] == "invalid":
                row["status"] = "duplicate"
        elif existing is not None:
            row["status"] = "existing"
            row["existing_id"] = str(existing.id)
        else:
            row["status"] = "valid"
        row["key"] = data.get(key_field)
    return rows


def _counts(rows, mode):
    counts = {"total": len(rows), "valid": 0, "invalid": 0,
              "duplicate": 0, "existing": 0}
    for row in rows:
        counts[row["status"]] += 1
    counts["will_create"] = counts["valid"]
    counts["will_update"] = counts["existing"] if mode == "create_or_update" else 0
    counts["will_skip"] = counts["total"] - counts["will_create"] \
        - counts["will_update"]
    return counts


def preview_import(db: Session, entity: str, mode: str, file_name: str,
                   content: bytes, user) -> ImportJob:
    if mode not in ("create_only", "create_or_update"):
        raise ApiError(422, "VALIDATION_ERROR", f"Unknown mode '{mode}'",
                       {"fields": {"mode": ["create_only|create_or_update"]}})
    sha = hashlib.sha256(content).hexdigest()
    already = (db.query(ImportJob)
               .filter_by(file_sha256=sha, entity_type=entity,
                          uploaded_by=user.id, status="COMMITTED").first())
    if already:
        raise ApiError(409, "CONFLICT",
                       "This exact file was already imported and committed "
                       f"(job {already.id})")
    rows = validate_rows(db, entity, parse_upload(entity, file_name, content))
    job = ImportJob(entity_type=entity, file_name=(file_name or "")[:255],
                    file_sha256=sha, uploaded_by=user.id, status="PREVIEWED",
                    mode=mode, counts=_counts(rows, mode),
                    errors=[{"row_number": r["row_number"], "key": r["key"],
                             "errors": r["errors"]}
                            for r in rows if r["errors"]],
                    parsed_rows=rows)
    db.add(job)
    db.flush()
    audit(db, user, "IMPORT_PREVIEWED", "import_job", job.id,
          after={"entity": entity, "file": job.file_name, "counts": job.counts})
    db.commit()
    db.refresh(job)
    return job


# ---------------- commit ----------------
def _upsert_machine_details(db, machine_id, data):
    if data.get("machine_type") is None and data.get("location") is None:
        return
    details = db.query(MachineDetails).filter_by(machine_id=machine_id).first()
    if details is None:
        details = MachineDetails(machine_id=machine_id)
        db.add(details)
    if data.get("machine_type") is not None:
        details.machine_type = data["machine_type"]
    if data.get("location") is not None:
        details.location = data["location"]


def _upsert_part_details(db, part_id, data):
    if data.get("product_category") is None \
            and data.get("customer_reference") is None:
        return
    details = db.query(PartDetails).filter_by(part_id=part_id).first()
    if details is None:
        details = PartDetails(part_id=part_id)
        db.add(details)
    if data.get("product_category") is not None:
        details.product_category = data["product_category"]
    if data.get("customer_reference") is not None:
        details.customer_reference = data["customer_reference"]


def _apply_machine(db, row, mode, user, summary):
    data = row["data"]
    machine = db.query(models.Machine).filter(
        func.upper(models.Machine.code) == data["machine_code"].upper()).first()
    if machine is not None and machine.deleted_at is not None:
        summary["skipped"] += 1
        return
    if machine is None:
        machine = models.Machine(
            area_id=uuid.UUID(data["area_id"]), code=data["machine_code"],
            name=data["machine_name"], description=data.get("description"),
            is_active=bool(data.get("active_status", True)))
        db.add(machine)
        db.flush()
        db.add(models.MachineQrCode(machine_id=machine.id,
                                    payload_token=uuid.uuid4(),
                                    status="ACTIVE", issued_by=user.id))
        summary["created"] += 1
    elif mode == "create_or_update":
        machine.area_id = uuid.UUID(data["area_id"])
        machine.name = data["machine_name"]
        if data.get("description") is not None:
            machine.description = data["description"]
        machine.is_active = bool(data.get("active_status", True))
        machine.version += 1
        summary["updated"] += 1
    else:
        summary["skipped"] += 1
        return
    _upsert_machine_details(db, machine.id, data)


def _apply_part(db, row, mode, user, summary):
    data = row["data"]
    part = db.query(models.Part).filter(
        func.upper(models.Part.part_number) ==
        data["part_number"].upper()).first()
    if part is not None and part.deleted_at is not None:
        summary["skipped"] += 1
        return
    revision_code = data.get("revision") or "A"
    if part is None:
        # part_description is both the display name and description on
        # create (the template has no separate name column).
        part = models.Part(part_number=data["part_number"],
                           name=data["part_description"],
                           description=data["part_description"],
                           is_active=bool(data.get("active_status", True)))
        db.add(part)
        db.flush()
        db.add(models.PartRevision(part_id=part.id,
                                   revision_code=revision_code,
                                   is_current=True))
        summary["created"] += 1
    elif mode == "create_or_update":
        # Never overwrite the part name silently: description/revision/
        # active/details only.
        part.description = data["part_description"]
        part.is_active = bool(data.get("active_status", True))
        part.version += 1
        revision = db.query(models.PartRevision).filter_by(
            part_id=part.id, revision_code=revision_code).first()
        db.query(models.PartRevision).filter_by(part_id=part.id).update(
            {"is_current": False})
        if revision is None:
            db.add(models.PartRevision(part_id=part.id,
                                       revision_code=revision_code,
                                       is_current=True))
        else:
            revision.is_current = True
        summary["updated"] += 1
    else:
        summary["skipped"] += 1
        return
    _upsert_part_details(db, part.id, data)


def _ensure_draft_version(db, user):
    """Latest DRAFT version; if none, clone latest PUBLISHED into a new
    DRAFT (same behaviour as POST /inspection-templates/{id}/versions);
    if no template exists at all, create GLOBAL-FPA + draft v1."""
    tv = _draft_or_published_version(db)
    if tv is not None and tv.status == "DRAFT":
        return tv
    if tv is not None:  # published only -> clone into draft
        template = tv.template
        latest = (db.query(models.InspectionTemplateVersion)
                  .filter_by(template_id=template.id)
                  .order_by(models.InspectionTemplateVersion
                            .version_number.desc()).first())
        draft = models.InspectionTemplateVersion(
            template_id=template.id,
            version_number=(latest.version_number + 1 if latest else 1),
            status="DRAFT", rule_set=dict(tv.rule_set or {}),
            rule_set_version=(tv.rule_set_version or 1) + 1,
            change_note="Created by checkpoint bulk import")
        db.add(draft)
        db.flush()
        for cv in tv.checkpoint_versions:
            db.add(models.CheckpointVersion(
                checkpoint_id=cv.checkpoint_id, template_version_id=draft.id,
                label=cv.label, instruction=cv.instruction,
                acceptance_criteria=cv.acceptance_criteria,
                result_type=cv.result_type, is_required=cv.is_required,
                is_enabled=cv.is_enabled, sort_order=cv.sort_order,
                numeric_min=cv.numeric_min, numeric_max=cv.numeric_max,
                unit=cv.unit, select_options=cv.select_options,
                ng_values=cv.ng_values, photo_required=cv.photo_required,
                config=dict(cv.config or {})))
        db.flush()
        return draft
    template = models.InspectionTemplate(
        code="GLOBAL-FPA", name="Global FPA Template",
        description="Created by checkpoint bulk import")
    db.add(template)
    db.flush()
    draft = models.InspectionTemplateVersion(
        template_id=template.id, version_number=1, status="DRAFT",
        rule_set=dict(models.DEFAULT_RULE_SET), rule_set_version=1,
        change_note="Created by checkpoint bulk import")
    db.add(draft)
    db.flush()
    return draft


def _apply_checkpoints(db, rows, mode, user, summary):
    applicable = [r for r in rows if r["status"] == "valid"
                  or (r["status"] == "existing" and mode == "create_or_update")]
    summary["skipped"] += len(rows) - len(applicable)
    if not applicable:
        return
    draft = _ensure_draft_version(db, user)
    summary["template_version_id"] = str(draft.id)
    summary["template_version_number"] = draft.version_number
    summary["template_status"] = draft.status
    existing_cv = {cv.checkpoint.code.upper(): cv
                   for cv in draft.checkpoint_versions if cv.checkpoint}
    used_ids = {cid for (cid,) in db.query(
        models.InspectionCheckpoint.checkpoint_id).distinct().all()}

    # Phase 1: move every checkpoint version this import will resequence
    # out of the way so swaps cannot hit uq_cp_version_order mid-import.
    offset = 100000
    for row in applicable:
        cv = existing_cv.get(row["data"]["checkpoint_code"])
        if cv is not None and cv.sort_order < offset:
            cv.sort_order += offset
    db.flush()

    for row in applicable:
        data = row["data"]
        code = data["checkpoint_code"]
        checkpoint = db.query(models.Checkpoint).filter(
            func.upper(models.Checkpoint.code) == code).first()
        active = bool(data.get("active_status", True))
        if checkpoint is not None and not active \
                and checkpoint.id in used_ids:
            # Became used between preview and commit: never deactivate.
            summary["skipped"] += 1
            summary.setdefault("warnings", []).append(
                f"{code}: used in inspections; deactivation refused")
            cv = existing_cv.get(code)
            if cv is not None and cv.sort_order >= offset:
                cv.sort_order -= offset  # restore original sequence
            continue
        created = checkpoint is None
        if created:
            checkpoint = models.Checkpoint(code=code, is_active=active)
            db.add(checkpoint)
            db.flush()
        else:
            checkpoint.is_active = active
        cv = existing_cv.get(code)
        if cv is None:
            cv = models.CheckpointVersion(
                checkpoint_id=checkpoint.id, template_version_id=draft.id,
                label=data["checkpoint_name"], result_type="PASS_FAIL",
                ng_values=["NG"], sort_order=data["sequence_number"],
                config={})
            db.add(cv)
            existing_cv[code] = cv
        cv.label = data["checkpoint_name"]
        if data.get("description") is not None:
            cv.instruction = data["description"]
        cv.is_required = bool(data.get("mandatory", True))
        cv.photo_required = bool(data.get("photo_required", False))
        cv.is_enabled = active
        cv.sort_order = data["sequence_number"]
        config = dict(cv.config or {})
        if data.get("inspection_category") is not None:
            config["inspection_category"] = data["inspection_category"]
        cv.config = config
        summary["created" if created else "updated"] += 1
    db.flush()


def commit_import(db: Session, job: ImportJob, user) -> dict:
    if job.status == "COMMITTED":
        raise ApiError(409, "CONFLICT", "Import job already committed")
    if job.status == "FAILED":
        raise ApiError(409, "CONFLICT",
                       "Import job failed; re-upload the file to retry")
    duplicate = (db.query(ImportJob)
                 .filter(ImportJob.file_sha256 == job.file_sha256,
                         ImportJob.entity_type == job.entity_type,
                         ImportJob.uploaded_by == job.uploaded_by,
                         ImportJob.status == "COMMITTED",
                         ImportJob.id != job.id).first())
    if duplicate:
        raise ApiError(409, "CONFLICT",
                       "This exact file was already imported and committed "
                       f"(job {duplicate.id})")
    rows = job.parsed_rows or []
    summary = {"created": 0, "updated": 0, "skipped": 0,
               "invalid": sum(1 for r in rows if r["status"] == "invalid"),
               "duplicate": sum(1 for r in rows if r["status"] == "duplicate"),
               "existing": sum(1 for r in rows if r["status"] == "existing"),
               "total": len(rows)}
    try:
        if job.entity_type == "checkpoints":
            _apply_checkpoints(db, rows, job.mode, user, summary)
        else:
            apply_fn = _apply_machine if job.entity_type == "machines" \
                else _apply_part
            for row in rows:
                if row["status"] in ("invalid", "duplicate"):
                    summary["skipped"] += 1
                    continue
                apply_fn(db, row, job.mode, user, summary)
        job.status = "COMMITTED"
        job.committed_at = _now()
        job.counts = {**(job.counts or {}), **summary}
        audit(db, user, "IMPORT_COMMITTED", "import_job", job.id,
              after={"entity": job.entity_type, "mode": job.mode,
                     "summary": {k: v for k, v in summary.items()
                                 if k != "warnings"}})
        db.commit()
    except ApiError:
        db.rollback()
        raise
    except Exception as exc:  # critical failure: nothing partially applied
        db.rollback()
        failed = db.query(ImportJob).filter_by(id=job.id).first()
        if failed is not None:
            failed.status = "FAILED"
            db.commit()
        raise ApiError(500, "IMPORT_FAILED",
                       f"Import failed and was rolled back: {exc}")
    return summary


# ---------------- error report ----------------
def _safe_cell(value):
    text = "" if value is None else str(value)
    if text[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text  # spreadsheet formula-injection guard
    return text


def build_error_report(job: ImportJob) -> bytes:
    columns = [c[0] for c in ENTITY_COLUMNS[job.entity_type]]
    wb = Workbook()
    ws = wb.active
    ws.title = "Import errors"
    headers = ["row_number", "status"] + columns + ["errors"]
    for idx, name in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=idx, value=name)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="9C0006")
        ws.column_dimensions[get_column_letter(idx)].width = \
            60 if name == "errors" else max(14, len(name) + 4)
    ws.freeze_panes = "A2"
    out_row = 2
    for row in job.parsed_rows or []:
        if row["status"] == "valid":
            continue
        values = [row["row_number"], row["status"]] + \
            [row["data"].get(c) for c in columns] + \
            ["; ".join(row.get("errors") or []) or
             ("already exists" if row["status"] == "existing" else "")]
        for idx, value in enumerate(values, start=1):
            ws.cell(row=out_row, column=idx, value=_safe_cell(value))
        out_row += 1
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
