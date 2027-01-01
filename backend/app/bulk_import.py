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
import zipfile
from datetime import datetime, timezone

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session, joinedload

from . import models
from .bulk_import_models import ImportJob, MachineDetails, PartDetails
from .deps import ApiError
from .services import audit

MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_ROWS = 5000
XLSX_MAGIC = b"PK\x03\x04"  # zip container; .xlsx is OOXML zip
# FPA-QA-011 zip-bomb caps, checked from the central directory BEFORE
# openpyxl decompresses anything. A real .xlsx has ~10-30 parts; the
# row cap (5,000) bounds legitimate sheet XML to a few MB, so these
# limits are generous for real templates and fatal to bombs.
MAX_ZIP_ENTRIES = 256
MAX_ZIP_UNCOMPRESSED_BYTES = 50 * 1024 * 1024
MAX_ZIP_COMPRESSION_RATIO = 100  # uncompressed:compressed, large entries


def _check_zip_caps(content: bytes) -> None:
    """Reject zip bombs / absurd containers before parsing (422)."""
    def reject(reason):
        raise ApiError(422, "VALIDATION_ERROR",
                       f"Workbook rejected: {reason}",
                       {"fields": {"file": [reason]}})
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            infos = zf.infolist()
    except zipfile.BadZipFile:
        reject("not a valid .xlsx (zip) container")
    if len(infos) > MAX_ZIP_ENTRIES:
        reject(f"too many zip entries ({len(infos)} > {MAX_ZIP_ENTRIES})")
    total_uncompressed = 0
    total_compressed = 0
    for info in infos:
        if info.flag_bits & 0x1:
            reject("encrypted zip entries are not accepted")
        total_uncompressed += info.file_size
        total_compressed += info.compress_size
        # Ratio only for large entries: tiny parts compress noisily.
        if info.file_size > 1024 * 1024 and info.compress_size > 0 and \
                info.file_size / info.compress_size > \
                MAX_ZIP_COMPRESSION_RATIO:
            reject("suspicious compression ratio (possible zip bomb)")
    if total_uncompressed > MAX_ZIP_UNCOMPRESSED_BYTES:
        reject(f"uncompressed size {total_uncompressed} bytes exceeds "
               f"{MAX_ZIP_UNCOMPRESSED_BYTES}-byte limit")
    if total_uncompressed > 1024 * 1024 and total_compressed > 0 and \
            total_uncompressed / total_compressed > \
            MAX_ZIP_COMPRESSION_RATIO:
        reject("suspicious overall compression ratio (possible zip bomb)")

# Bulk import is Admin-only for every entity (matrix Bulk
# No/No/View/Yes); QM holds bulk_import:read for history/templates.
# Checkpoint imports land in a DRAFT template version — publishing a
# standard stays QM-only, so this never lets Admin publish.
ENTITY_PERMISSION = {
    "machines": "bulk_import:manage",
    "parts": "bulk_import:manage",
    "checkpoints": "bulk_import:manage",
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
        "   Blank = default on create (active/mandatory YES, photo NO); on create_or_update blank keeps the stored value.",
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
                  "revision defaults to A when blank on create; blank on update keeps the",
                  "current revision. A new revision becomes current."]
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
    _check_zip_caps(content)
    try:
        # data_only=False so formula cells are visible (data_type 'f') and
        # can be rejected instead of trusting cached values.
        wb = load_workbook(io.BytesIO(content), data_only=False)
    except Exception:
        raise ApiError(422, "VALIDATION_ERROR", "Could not parse .xlsx file",
                       {"fields": {"file": ["unparseable"]}})
    # Sparse-cell dimension bomb: one cell at XFD1048576 in a ~5 KB
    # file makes max_row/max_column span the whole grid, and the
    # iter_rows below then materialises ~17 billion cells (probe:
    # >30 s and counting) despite the zip caps. Legitimate imports
    # are <=MAX_ROWS data rows under <=7 known headers, so a sheet
    # dimension far beyond that is rejected before iterating.
    for sheet in wb.worksheets:
        if sheet.max_column > 128 or sheet.max_row > MAX_ROWS + 5000:
            raise ApiError(
                422, "VALIDATION_ERROR",
                "Workbook sheet dimensions are implausibly large "
                f"({sheet.max_row} rows x {sheet.max_column} columns); "
                "remove stray far-away cells/formatting and re-upload",
                {"fields": {"file": ["sheet dimensions too large"]}})
    ws = None
    for sheet in wb.worksheets:
        if sheet.title.strip().lower() != "instructions":
            ws = sheet
            break
    if ws is None or ws.max_row < 1:
        raise ApiError(422, "VALIDATION_ERROR", "Workbook has no data sheet",
                       {"fields": {"file": ["empty"]}})

    # Single pass over the sheet. ws[row_number] per row re-enters
    # openpyxl's range machinery 5,000 times; iter_rows walks the
    # already-parsed cells once.
    sheet_rows = ws.iter_rows(min_row=1, max_row=ws.max_row,
                              max_col=ws.max_column)
    headers = [(_cell_text(cell.value) or "").lower()
               for cell in next(sheet_rows, ())]
    while headers and not headers[-1]:
        headers.pop()
    expected = [c[0] for c in ENTITY_COLUMNS[entity]]
    # Only required columns must be present as headers: a hand-made file
    # with just machine_code/machine_name/production_area is valid —
    # omitted optional columns read as blank (their documented default).
    # Previously every optional column was demanded and misreported as
    # "Missing required columns: machine_type, location, ...".
    missing = [name for name, required, _max in ENTITY_COLUMNS[entity]
               if required and name not in headers]
    if missing:
        raise ApiError(422, "VALIDATION_ERROR",
                       f"Missing required columns: {', '.join(missing)}",
                       {"fields": {"columns": missing}})
    if len(set(headers)) != len(headers):
        raise ApiError(422, "VALIDATION_ERROR", "Duplicate column headers",
                       {"fields": {"columns": ["duplicate header"]}})
    col_index = {name: headers.index(name) if name in headers else None
                 for name in expected}

    rows = []
    for row_number, cells in enumerate(sheet_rows, start=2):
        data, errors = {}, []
        blank = True
        for name in expected:
            idx = col_index[name]
            cell = cells[idx] if idx is not None and idx < len(cells) else None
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
def _parse_bool(row, field):
    """Blank stays None: defaults apply only on create, while a blank
    on create_or_update keeps the stored value (same rule as blank
    description/details). Defaulting at preview time silently
    reactivated inactive machines/parts and flipped checkpoint
    mandatory/photo gates on update."""
    raw = row["data"].get(field)
    if raw is None:
        row["data"][field] = None
        return
    low = raw.strip().lower()
    if low in _TRUE:
        row["data"][field] = True
    elif low in _FALSE:
        row["data"][field] = False
    else:
        row["errors"].append(f"{field}: invalid value '{raw}'")
        row["data"][field] = None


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
    # Same start set as the export guards (_safe_cell / reports._safe:
    # = + - @ | %), checked after stripping whitespace, C0/DEL control
    # chars and a BOM — a "\x7f=cmd" / "\ufeff=cmd" / "-2+3" name used
    # to preview valid and commit, relying solely on export escaping.
    for name, value in data.items():
        if not isinstance(value, str):
            continue
        stripped = "".join(
            ch for ch in value
            if ch not in "\t\r\n" and ord(ch) >= 32 and ord(ch) != 127
            and ch != "\ufeff").lstrip(" \t\r\n")
        if stripped[:1] in ("=", "+", "-", "@", "|", "%"):
            row["errors"].append(
                f"{name}: must not start with '{stripped[0]}'")


def _area_lookup(db):
    # Column-only rows (id/code/name/is_active), not ORM entities: preview
    # must not load thousands of master-data objects into the session
    # identity map, where every later flush dirty-checks all of them.
    lookup = {}
    areas = db.execute(select(models.ProductionArea.id,
                              models.ProductionArea.code,
                              models.ProductionArea.name,
                              models.ProductionArea.is_active)).all()
    for area in areas:
        lookup[area.code.strip().lower()] = area
        lookup[area.name.strip().lower()] = area
    return lookup


def _draft_or_published_version(db):
    """Latest DRAFT template version (GLOBAL-FPA preferred), else latest
    PUBLISHED, else None. Used for checkpoint sequence/existing checks."""
    drafts = (db.query(models.InspectionTemplateVersion)
              .options(joinedload(
                  models.InspectionTemplateVersion.template))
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
    file_keys = {((r["data"].get(key_field) or "").upper())
                 for r in rows if r["data"].get(key_field)}
    # Preload existing records ONCE, column-only, restricted to the codes
    # in this file (one func.upper(...) IN (...) scan, not one scan per
    # row, and no ORM entities polluting the session identity map).
    # Row objects expose .id / .deleted_at exactly as the ORM objects did.
    if entity == "machines" and file_keys:
        existing_machines = {
            m.code.upper(): m for m in db.execute(
                select(models.Machine.id, models.Machine.code,
                       models.Machine.deleted_at)
                .where(func.upper(models.Machine.code).in_(file_keys))).all()}
    elif entity == "parts" and file_keys:
        existing_parts = {
            p.part_number.upper(): p for p in db.execute(
                select(models.Part.id, models.Part.part_number,
                       models.Part.deleted_at)
                .where(func.upper(models.Part.part_number)
                       .in_(file_keys))).all()}
    elif entity == "checkpoints":
        if file_keys:
            existing_checkpoints = {
                c.code.upper(): c for c in db.execute(
                    select(models.Checkpoint.id, models.Checkpoint.code)
                    .where(func.upper(models.Checkpoint.code)
                           .in_(file_keys))).all()}
        if existing_checkpoints:
            used_checkpoint_ids = {
                cid for (cid,) in db.execute(
                    select(models.InspectionCheckpoint.checkpoint_id)
                    .where(models.InspectionCheckpoint.checkpoint_id.in_(
                        [c.id for c in existing_checkpoints.values()]))
                    .distinct()).all()}
        tv = _draft_or_published_version(db)
        if tv:
            # One join query for sequence owners; tv.checkpoint_versions
            # + cv.checkpoint was an N+1 lazy load per checkpoint version.
            seq_owner = {
                sort_order: code.upper() for sort_order, code in db.execute(
                    select(models.CheckpointVersion.sort_order,
                           models.Checkpoint.code)
                    .join(models.Checkpoint,
                          models.Checkpoint.id ==
                          models.CheckpointVersion.checkpoint_id)
                    .where(models.CheckpointVersion.template_version_id
                           == tv.id)).all()}
    seen_keys, seen_seqs = set(), set()
    for row in rows:
        data = row["data"]
        _validate_common(entity, row)
        _parse_bool(row, "active_status")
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
            _parse_bool(row, "mandatory")
            _parse_bool(row, "photo_required")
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
    # Column-only: loading the whole committed job would drag its
    # parsed_rows JSON (up to 5,000 rows) into memory just for the id.
    already_id = db.execute(
        select(ImportJob.id).where(
            ImportJob.file_sha256 == sha, ImportJob.entity_type == entity,
            ImportJob.uploaded_by == user.id,
            ImportJob.status == "COMMITTED")).scalar()
    if already_id:
        raise ApiError(409, "CONFLICT",
                       "This exact file was already imported and committed "
                       f"(job {already_id})")
    rows = validate_rows(db, entity, parse_upload(entity, file_name, content))
    job = ImportJob(id=uuid.uuid4(), created_at=_now(),
                    entity_type=entity, file_name=(file_name or "")[:255],
                    file_sha256=sha, uploaded_by=user.id, status="PREVIEWED",
                    mode=mode, counts=_counts(rows, mode),
                    errors=[{"row_number": r["row_number"], "key": r["key"],
                             "errors": r["errors"]}
                            for r in rows if r["errors"]],
                    parsed_rows=rows)
    db.add(job)
    audit(db, user, "IMPORT_PREVIEWED", "import_job", job.id,
          after={"entity": entity, "file": job.file_name, "counts": job.counts})
    db.commit()
    # No db.refresh(job): it re-read the parsed_rows JSON from the DB.
    # expire_on_commit=False and every field was set above, so the
    # in-memory job is already complete for the response.
    return job


# ---------------- commit ----------------
# Commit is batched: existing records / details / revisions are preloaded
# into dicts with a constant number of queries, new rows are collected
# and inserted with add_all + ONE flush. The previous per-row version did
# a func.upper(code) = ? table scan, a details query and a flush() for
# every row; each flush also dirty-checks every object already in the
# session, so commit was O(rows^2) (5,000 rows: 262 s measured, see
# docs/evidence/bulk-import-perf.md). Explicit UUIDs on new rows let QR
# codes / revisions / details reference them without flushing first.

def _apply_machines(db, rows, mode, user, summary):
    applicable = [r for r in rows
                  if r["status"] not in ("invalid", "duplicate")]
    summary["skipped"] += len(rows) - len(applicable)
    if not applicable:
        return
    codes = {r["data"]["machine_code"].upper() for r in applicable}
    existing = {m.code.upper(): m for m in db.query(models.Machine).filter(
        func.upper(models.Machine.code).in_(codes)).all()}
    details_by_machine = {}
    if existing:
        details_by_machine = {
            d.machine_id: d for d in db.query(MachineDetails).filter(
                MachineDetails.machine_id.in_(
                    [m.id for m in existing.values()])).all()}
    new_objects = []
    new_children = []
    area_ids = {}
    for row in applicable:
        data = row["data"]
        code = data["machine_code"].upper()
        machine = existing.get(code)
        if machine is not None and machine.deleted_at is not None:
            summary["skipped"] += 1
            continue
        if data["area_id"] not in area_ids:
            area_ids[data["area_id"]] = uuid.UUID(data["area_id"])
        if machine is None:
            machine = models.Machine(
                id=uuid.uuid4(), area_id=area_ids[data["area_id"]],
                code=data["machine_code"], name=data["machine_name"],
                description=data.get("description"),
                is_active=data.get("active_status") is not False)
            existing[code] = machine
            new_objects.append(machine)
            new_children.append(models.MachineQrCode(
                machine_id=machine.id, payload_token=uuid.uuid4(),
                status="ACTIVE", issued_by=user.id))
            summary["created"] += 1
        elif mode == "create_or_update":
            machine.area_id = area_ids[data["area_id"]]
            machine.name = data["machine_name"]
            if data.get("description") is not None:
                machine.description = data["description"]
            if data.get("active_status") is not None:
                machine.is_active = bool(data["active_status"])
            machine.version += 1
            summary["updated"] += 1
        else:
            summary["skipped"] += 1
            continue
        if data.get("machine_type") is not None \
                or data.get("location") is not None:
            details = details_by_machine.get(machine.id)
            if details is None:
                details = MachineDetails(machine_id=machine.id)
                details_by_machine[machine.id] = details
                new_children.append(details)
            if data.get("machine_type") is not None:
                details.machine_type = data["machine_type"]
            if data.get("location") is not None:
                details.location = data["location"]
    db.add_all(new_objects)
    db.flush()  # parents first: FK enforcement (PG + SQLite pragma)
    db.add_all(new_children)
    db.flush()


def _apply_parts(db, rows, mode, user, summary):
    applicable = [r for r in rows
                  if r["status"] not in ("invalid", "duplicate")]
    summary["skipped"] += len(rows) - len(applicable)
    if not applicable:
        return
    numbers = {r["data"]["part_number"].upper() for r in applicable}
    existing = {p.part_number.upper(): p
                for p in db.query(models.Part).filter(
                    func.upper(models.Part.part_number).in_(numbers)).all()}
    details_by_part = {}
    revisions_by_part = {}
    if existing:
        part_ids = [p.id for p in existing.values()]
        details_by_part = {
            d.part_id: d for d in db.query(PartDetails).filter(
                PartDetails.part_id.in_(part_ids)).all()}
        for revision in db.query(models.PartRevision).filter(
                models.PartRevision.part_id.in_(part_ids)).all():
            revisions_by_part.setdefault(revision.part_id, []).append(revision)
    new_objects = []
    new_children = []
    for row in applicable:
        data = row["data"]
        number = data["part_number"].upper()
        part = existing.get(number)
        if part is not None and part.deleted_at is not None:
            summary["skipped"] += 1
            continue
        # Blank revision defaults to "A" ONLY on create. On
        # create_or_update a blank cell means "keep the current
        # revision" — defaulting it to "A" silently reverted a part
        # whose current revision had moved on (e.g. B -> A).
        revision_code = data.get("revision") or None
        if part is None:
            # part_description is both the display name and description on
            # create (the template has no separate name column).
            part = models.Part(
                id=uuid.uuid4(), part_number=data["part_number"],
                name=data["part_description"],
                description=data["part_description"],
                is_active=data.get("active_status") is not False)
            existing[number] = part
            revision = models.PartRevision(
                part_id=part.id, revision_code=revision_code or "A",
                is_current=True)
            revisions_by_part[part.id] = [revision]
            new_objects.append(part)
            new_children.append(revision)
            summary["created"] += 1
        elif mode == "create_or_update":
            # Never overwrite the part name silently: description/revision/
            # active/details only.
            part.description = data["part_description"]
            if data.get("active_status") is not None:
                part.is_active = bool(data["active_status"])
            part.version += 1
            revisions = revisions_by_part.setdefault(part.id, [])
            if revision_code is not None or not revisions:
                # Explicit revision switches current; a part with no
                # revision rows at all still gets the "A" default so
                # it is never left without a current revision.
                code = revision_code or "A"
                revision = next((r for r in revisions
                                 if r.revision_code.strip().casefold()
                                 == code.strip().casefold()), None)
                for other in revisions:
                    other.is_current = False
                if revision is None:
                    revision = models.PartRevision(
                        part_id=part.id, revision_code=code,
                        is_current=True)
                    revisions.append(revision)
                    new_children.append(revision)
                else:
                    revision.is_current = True
            # else: blank revision on update — current revision untouched.
            summary["updated"] += 1
        else:
            summary["skipped"] += 1
            continue
        if data.get("product_category") is not None \
                or data.get("customer_reference") is not None:
            details = details_by_part.get(part.id)
            if details is None:
                details = PartDetails(part_id=part.id)
                details_by_part[part.id] = details
                new_children.append(details)
            if data.get("product_category") is not None:
                details.product_category = data["product_category"]
            if data.get("customer_reference") is not None:
                details.customer_reference = data["customer_reference"]
    db.add_all(new_objects)
    db.flush()  # parents first: FK enforcement
    db.add_all(new_children)
    db.flush()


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
            id=uuid.uuid4(), template_id=template.id,
            version_number=(latest.version_number + 1 if latest else 1),
            status="DRAFT", rule_set=dict(tv.rule_set or {}),
            rule_set_version=(tv.rule_set_version or 1) + 1,
            change_note="Created by checkpoint bulk import")
        db.add(draft)
        db.flush()
        db.add_all(models.CheckpointVersion(
                checkpoint_id=cv.checkpoint_id, template_version_id=draft.id,
                label=cv.label, instruction=cv.instruction,
                acceptance_criteria=cv.acceptance_criteria,
                result_type=cv.result_type, is_required=cv.is_required,
                is_enabled=cv.is_enabled, sort_order=cv.sort_order,
                numeric_min=cv.numeric_min, numeric_max=cv.numeric_max,
                unit=cv.unit, select_options=cv.select_options,
                ng_values=cv.ng_values, photo_required=cv.photo_required,
                config=dict(cv.config or {}))
                   for cv in tv.checkpoint_versions)
        db.flush()
        return draft
    template = models.InspectionTemplate(
        id=uuid.uuid4(), code="GLOBAL-FPA", name="Global FPA Template",
        description="Created by checkpoint bulk import")
    draft = models.InspectionTemplateVersion(
        id=uuid.uuid4(), template_id=template.id, version_number=1,
        status="DRAFT", rule_set=dict(models.DEFAULT_RULE_SET),
        rule_set_version=1,
        change_note="Created by checkpoint bulk import")
    db.add(template)
    db.flush()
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
    # Preload once: checkpoint versions of the draft (one join query, not
    # draft.checkpoint_versions + cv.checkpoint lazy loads), the
    # checkpoints named in this file (one func.upper IN scan, not one
    # scan per row), and which of those are used in inspections.
    existing_cv = {}
    for cv, code in db.query(models.CheckpointVersion, models.Checkpoint.code) \
            .join(models.Checkpoint,
                  models.Checkpoint.id ==
                  models.CheckpointVersion.checkpoint_id) \
            .filter(models.CheckpointVersion.template_version_id
                    == draft.id).all():
        existing_cv[code.upper()] = cv
    codes = {r["data"]["checkpoint_code"].upper() for r in applicable}
    existing = {c.code.upper(): c for c in db.query(models.Checkpoint).filter(
        func.upper(models.Checkpoint.code).in_(codes)).all()}
    used_ids = set()
    if existing:
        used_ids = {cid for (cid,) in db.execute(
            select(models.InspectionCheckpoint.checkpoint_id)
            .where(models.InspectionCheckpoint.checkpoint_id.in_(
                [c.id for c in existing.values()])).distinct()).all()}

    # Phase 1: move every checkpoint version this import will resequence
    # out of the way so swaps cannot hit uq_cp_version_order mid-import.
    offset = 100000
    for row in applicable:
        cv = existing_cv.get(row["data"]["checkpoint_code"].upper())
        if cv is not None and cv.sort_order < offset:
            cv.sort_order += offset
    db.flush()

    new_objects = []
    new_children = []
    for row in applicable:
        data = row["data"]
        code = data["checkpoint_code"]
        checkpoint = existing.get(code.upper())
        active = data.get("active_status")  # None = blank: keep stored
        if checkpoint is not None and active is False \
                and checkpoint.id in used_ids:
            # Became used between preview and commit: never deactivate.
            summary["skipped"] += 1
            summary.setdefault("warnings", []).append(
                f"{code}: used in inspections; deactivation refused")
            cv = existing_cv.get(code.upper())
            if cv is not None and cv.sort_order >= offset:
                cv.sort_order -= offset  # restore original sequence
            continue
        created = checkpoint is None
        if created:
            checkpoint = models.Checkpoint(
                id=uuid.uuid4(), code=code, is_active=active is not False)
            existing[code.upper()] = checkpoint
            new_objects.append(checkpoint)
        elif active is not None:
            checkpoint.is_active = active
        cv = existing_cv.get(code.upper())
        cv_created = cv is None
        if cv_created:
            cv = models.CheckpointVersion(
                checkpoint_id=checkpoint.id, template_version_id=draft.id,
                label=data["checkpoint_name"], result_type="PASS_FAIL",
                ng_values=["NG"], sort_order=data["sequence_number"],
                config={})
            new_children.append(cv)
            existing_cv[code.upper()] = cv
        cv.label = data["checkpoint_name"]
        if data.get("description") is not None:
            cv.instruction = data["description"]
        # Blank booleans: create defaults for a new checkpoint version,
        # keep the stored gates when updating an existing one.
        if data.get("mandatory") is not None:
            cv.is_required = bool(data["mandatory"])
        elif cv_created:
            cv.is_required = True
        if data.get("photo_required") is not None:
            cv.photo_required = bool(data["photo_required"])
        elif cv_created:
            cv.photo_required = False
        if active is not None:
            cv.is_enabled = active
        elif cv_created:
            cv.is_enabled = checkpoint.is_active
        cv.sort_order = data["sequence_number"]
        config = dict(cv.config or {})
        if data.get("inspection_category") is not None:
            config["inspection_category"] = data["inspection_category"]
        cv.config = config
        summary["created" if created else "updated"] += 1
    db.add_all(new_objects)
    db.flush()  # parents first: FK enforcement
    db.add_all(new_children)
    db.flush()


def _committed_duplicate_id(db, job_id, file_sha256, entity_type,
                            uploaded_by):
    """Id of another COMMITTED job for the same exact file, or None.
    Column-only so parsed_rows JSON is never loaded for this check."""
    return db.execute(
        select(ImportJob.id).where(
            ImportJob.file_sha256 == file_sha256,
            ImportJob.entity_type == entity_type,
            ImportJob.uploaded_by == uploaded_by,
            ImportJob.status == "COMMITTED",
            ImportJob.id != job_id)).scalar()


def commit_import(db: Session, job: ImportJob, user) -> dict:
    if job.status == "COMMITTED":
        raise ApiError(409, "CONFLICT", "Import job already committed")
    if job.status == "FAILED":
        raise ApiError(409, "CONFLICT",
                       "Import job failed; re-upload the file to retry")
    # Capture primitives now: after a rollback the ORM job is expired and
    # touching it would reload parsed_rows just to read its id.
    job_id, file_sha256 = job.id, job.file_sha256
    entity_type, uploaded_by, mode = job.entity_type, job.uploaded_by, job.mode
    duplicate_id = _committed_duplicate_id(
        db, job_id, file_sha256, entity_type, uploaded_by)
    if duplicate_id:
        raise ApiError(409, "CONFLICT",
                       "This exact file was already imported and committed "
                       f"(job {duplicate_id})")
    rows = job.parsed_rows or []
    summary = {"created": 0, "updated": 0, "skipped": 0,
               "invalid": sum(1 for r in rows if r["status"] == "invalid"),
               "duplicate": sum(1 for r in rows if r["status"] == "duplicate"),
               "existing": sum(1 for r in rows if r["status"] == "existing"),
               "total": len(rows)}
    try:
        if entity_type == "checkpoints":
            _apply_checkpoints(db, rows, mode, user, summary)
        elif entity_type == "machines":
            _apply_machines(db, rows, mode, user, summary)
        else:
            _apply_parts(db, rows, mode, user, summary)
        job.status = "COMMITTED"
        job.committed_at = _now()
        job.counts = {**(job.counts or {}), **summary}
        audit(db, user, "IMPORT_COMMITTED", "import_job", job_id,
              after={"entity": entity_type, "mode": mode,
                     "summary": {k: v for k, v in summary.items()
                                 if k != "warnings"}})
        db.commit()
    except ApiError:
        db.rollback()
        raise
    except IntegrityError:
        # Concurrent duplicate commit: both jobs passed the check above,
        # so the loser hits a unique constraint instead -- machines.code /
        # parts.part_number / checkpoints.code, or the partial unique
        # index uq_import_jobs_committed_file (the only guard that fires
        # in create_or_update mode). That is a clean 409, not a 500, and
        # the whole import has been rolled back (no double-creation).
        # The job is left PREVIEWED, exactly as on the sequential
        # duplicate path above, so a retry also returns a clean 409.
        db.rollback()
        duplicate_id = _committed_duplicate_id(
            db, job_id, file_sha256, entity_type, uploaded_by)
        if duplicate_id:
            raise ApiError(
                409, "IMPORT_DUPLICATE",
                "This exact file was already imported and committed "
                f"(job {duplicate_id})")
        raise ApiError(
            409, "IMPORT_DUPLICATE",
            "Import conflicts with records created concurrently; "
            "nothing was applied, re-preview the file to see current state")
    except OperationalError as exc:
        # SQLite writer-lock timeout while a concurrent commit of the
        # same file was in flight: if that commit landed, this is the
        # same duplicate case as above, not a server error.
        db.rollback()
        if "locked" in str(exc).lower() or "busy" in str(exc).lower():
            duplicate_id = _committed_duplicate_id(
                db, job_id, file_sha256, entity_type, uploaded_by)
            if duplicate_id:
                raise ApiError(
                    409, "IMPORT_DUPLICATE",
                    "This exact file was already imported and committed "
                    f"(job {duplicate_id})")
        _mark_import_failed(db, job_id)
        raise ApiError(500, "IMPORT_FAILED",
                       "Import failed and was rolled back")
    except Exception:
        # Critical failure: nothing partially applied. The raw exception
        # (SQL text, constraint names) is not leaked to the client.
        db.rollback()
        _mark_import_failed(db, job_id)
        raise ApiError(500, "IMPORT_FAILED",
                       "Import failed and was rolled back")
    return summary


def _mark_import_failed(db, job_id):
    db.execute(update(ImportJob).where(ImportJob.id == job_id)
               .values(status="FAILED"))
    db.commit()


# ---------------- error report ----------------
def _safe_cell(value):
    text = "" if value is None else str(value)
    # Strip C0/DEL controls (except tab/CR/LF handled below) so a
    # control-char prefix cannot smuggle a formula past the check.
    text = "".join(ch for ch in text
                   if (ch in "\t\r\n" or ord(ch) >= 32 and ord(ch) != 127)
                   and ch != "\ufeff")
    # Same guard as app.reports._safe: leading whitespace must not smuggle
    # a formula past the check, and |/% are formula starts in some
    # spreadsheet apps (Lotus/legacy import modes).
    if text[:1] in ("\t", "\r") or \
            text.lstrip(" \t\r\n")[:1] in ("=", "+", "-", "@", "|", "%"):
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
