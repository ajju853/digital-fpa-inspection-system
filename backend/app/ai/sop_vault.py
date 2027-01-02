"""SOP Vault service (AI V2): upload / approve / list / download.

Rules: QE/QM upload, QM-only four-eyes approve, only APPROVED
versions are indexed (outbox row written in the approve
transaction) or visible to INSPECTOR/STORE_RECEIVER. PDFs are
magic-byte checked, capped at 15MB, sha256-pinned, stored under
STORAGE_DIR/sop_vault/ with server-generated names. Text extraction
is local only: pypdf if installed, else a bounded stdlib fallback;
near-zero text density parks the version in OCR_CHECK (never
indexed) unless AI_OCR_ENABLED=1 and local tesseract+pdftoppm run.
No cloud, no external calls.
"""
import base64
import hashlib
import io
import os
import re
import shutil
import subprocess
import tempfile
import uuid
import zlib
from pathlib import Path

from ..config import get_settings
from .models import (ALL_ROLES, AiChunk, AiDocument, AiIndexOutbox,
                     SopDocument, SopVersion, role_scope_str)
from .retriever import user_role_codes

MAX_PDF_BYTES = 15 * 1024 * 1024
# Decompression/extraction caps (M7): a 15MB PDF must not expand
# into unbounded memory/text (zip-bomb streams, 10k-page docs).
MAX_PDF_PAGES = 200
MAX_EXTRACTED_CHARS = 2_000_000
MAX_STREAM_DECOMPRESSED_BYTES = 8 * 1024 * 1024
MAX_TOTAL_DECOMPRESSED_BYTES = 32 * 1024 * 1024
# Below this many extracted chars per page the PDF is treated as a
# scanned image: OCR_CHECK, human/QM decision, never auto-indexed.
MIN_CHARS_PER_PAGE = 20
PRIVILEGED_VIEW_ROLES = ("QUALITY_ENGINEER", "QUALITY_MANAGER",
                         "ADMINISTRATOR")


class SopError(Exception):
    def __init__(self, status_code, code, message):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


def parse_role_scope(raw) -> str:
    """Validate a comma list of blueprint roles -> ',ROLE,...'."""
    if raw is None or str(raw).strip() == "":
        roles = ["INSPECTOR", "QUALITY_ENGINEER", "QUALITY_MANAGER",
                 "ADMINISTRATOR"]
    else:
        roles = [r.strip().upper() for r in str(raw).split(",")
                 if r.strip()]
    bad = [r for r in roles if r not in ALL_ROLES]
    if bad or not roles:
        raise SopError(422, "VALIDATION_ERROR",
                       f"role_scope roles must be among {ALL_ROLES}")
    # Stable blueprint order, deduped.
    return role_scope_str([r for r in ALL_ROLES if r in roles])


def _a85(raw: bytes):
    try:
        return base64.a85decode(raw.rstrip(b"~>"), adobe=False)
    except Exception:
        return None


def _fallback_extract(data: bytes):
    """Bounded stdlib PDF text extraction (uncompressed + Flate
    streams, Tj/TJ operators). Used only when pypdf is absent."""
    pages = len(re.findall(rb"/Type\s*/Page(?![a-zA-Z])", data))
    texts = []
    total_decompressed = 0
    for match in re.finditer(rb"stream\r?\n(.*?)endstream", data, re.S):
        raw = match.group(1).rstrip(b"\r\n")
        # ReportLab-style ASCII85+Flate streams, plain Flate, or raw.
        # Bounded decompress: never materialise more than the cap
        # from one stream (or in total), however small the input.
        for candidate in (raw, _a85(raw)):
            if candidate is None:
                continue
            try:
                raw = zlib.decompressobj().decompress(
                    candidate, MAX_STREAM_DECOMPRESSED_BYTES + 1)
                break
            except zlib.error:
                continue
        if len(raw) > MAX_STREAM_DECOMPRESSED_BYTES:
            continue  # oversized stream: skip, never index it
        total_decompressed += len(raw)
        if total_decompressed > MAX_TOTAL_DECOMPRESSED_BYTES:
            break
        if b"Tj" not in raw and b"TJ" not in raw:
            continue
        for lit in re.finditer(rb"\((?:\\.|[^\\()])*\)\s*(?:Tj|')",
                               raw):
            texts.append(lit.group(0))
        for arr in re.finditer(rb"\[(.*?)\]\s*TJ", raw, re.S):
            texts.extend(re.findall(rb"\((?:\\.|[^\\()])*\)",
                                    arr.group(1)))
    out = []
    for lit in texts:
        body = lit[1:lit.rindex(b")")]
        body = (body.replace(b"\\(", b"(").replace(b"\\)", b")")
                .replace(b"\\\\", b"\\").replace(b"\\n", b"\n"))
        out.append(body.decode("utf-8", "ignore"))
    return " ".join(out).strip()[:MAX_EXTRACTED_CHARS + 1], pages


def extract_pdf_text(data: bytes):
    """(text, page_count, parser). Never raises on a bad PDF."""
    try:
        from pypdf import PdfReader
    except ImportError:
        try:
            from PyPDF2 import PdfReader  # noqa: F401
        except ImportError:
            text, pages = _fallback_extract(data)
            return text, pages, "FALLBACK"
    try:
        reader = PdfReader(io.BytesIO(data))
        pages = len(reader.pages)
        parts, total = [], 0
        # Extract at most the page/text caps; upload_sop rejects
        # over-cap documents, so extraction itself stays bounded.
        for page in reader.pages[:MAX_PDF_PAGES]:
            piece = page.extract_text() or ""
            parts.append(piece)
            total += len(piece)
            if total > MAX_EXTRACTED_CHARS:
                break
        return "\n".join(parts).strip()[:MAX_EXTRACTED_CHARS + 1], \
            pages, "PYPDF"
    except Exception:
        text, pages = _fallback_extract(data)
        return text, pages, "FALLBACK"


def _ocr_enabled() -> bool:
    return os.environ.get("AI_OCR_ENABLED", "0").strip().lower() \
        in ("1", "true", "yes", "on")


def _try_local_ocr(data: bytes):
    """Local tesseract OCR of rendered pages; None if unavailable.
    Only called when AI_OCR_ENABLED=1. Bounded pages/time."""
    if not _ocr_enabled():
        return None
    tesseract, pdftoppm = shutil.which("tesseract"), \
        shutil.which("pdftoppm")
    if not tesseract or not pdftoppm:
        return None
    try:
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / "in.pdf"
            pdf.write_bytes(data)
            subprocess.run(
                [pdftoppm, "-png", "-r", "200", "-f", "1", "-l", "20",
                 str(pdf), str(Path(tmp) / "page")],
                check=True, timeout=120, capture_output=True)
            texts = []
            for img in sorted(Path(tmp).glob("page*.png")):
                done = subprocess.run(
                    [tesseract, str(img), "stdout"], check=True,
                    timeout=60, capture_output=True, text=True)
                texts.append(done.stdout)
            text = "\n".join(texts).strip()
            return text or None
    except Exception:
        return None


def _storage_root() -> Path:
    return Path(get_settings().storage_dir)


def upload_sop(db, user, data: bytes, *, doc_code, title, rev_code,
               category=None, machine_id=None, part_id=None,
               role_scope=None):
    """Create/find the SopDocument and add a PENDING/OCR_CHECK
    version. Caller commits. Returns (document, version)."""
    if not data or not data.startswith(b"%PDF-"):
        raise SopError(422, "VALIDATION_ERROR",
                       "Uploaded file is not a PDF (%PDF- magic "
                       "bytes required)")
    if len(data) > MAX_PDF_BYTES:
        raise SopError(413, "PAYLOAD_TOO_LARGE",
                       "SOP PDF exceeds the 15MB limit")
    # Structural + active-content validation (same gate as gauge
    # certificates): magic bytes alone let script/action/embedded
    # -file PDFs into the vault for later download.
    from ..upload_validation import (InvalidUploadError,
                                     validate_pdf_bytes)
    try:
        validate_pdf_bytes(data)
    except InvalidUploadError as exc:
        raise SopError(422, "VALIDATION_ERROR", str(exc)) from exc
    doc_code = str(doc_code or "").strip()
    title = str(title or "").strip()
    rev_code = str(rev_code or "").strip()
    if len(doc_code) > 64 or len(title) > 512 or len(rev_code) > 64 \
            or (category and len(str(category)) > 128):
        raise SopError(422, "VALIDATION_ERROR",
                       "doc_code/rev_code max 64, title max 512, "
                       "category max 128 characters")
    if not __import__("re").fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]*", doc_code or "") \
            or not __import__("re").fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]*", rev_code or ""):
        raise SopError(422, "VALIDATION_ERROR",
                       "doc_code/rev_code: letters, digits, . _ / - only")
    if not doc_code or not title or not rev_code:
        raise SopError(422, "VALIDATION_ERROR",
                       "doc_code, title and rev_code are required")
    from .. import models
    if machine_id is not None and db.query(models.Machine.id) \
            .filter_by(id=machine_id).first() is None:
        raise SopError(422, "VALIDATION_ERROR", "machine_id not found")
    if part_id is not None and db.query(models.Part.id) \
            .filter_by(id=part_id).first() is None:
        raise SopError(422, "VALIDATION_ERROR", "part_id not found")
    scope = parse_role_scope(role_scope)
    doc = db.query(SopDocument).filter_by(doc_code=doc_code).first()
    if doc is None:
        # Brand-new document: no live approved revision exists, so
        # the supplied metadata seeds the document (still invisible
        # to non-privileged roles until a version is APPROVED).
        doc = SopDocument(doc_code=doc_code, title=title,
                          category=(category or None),
                          machine_id=machine_id, part_id=part_id,
                          role_scope=scope, is_active=True)
        db.add(doc)
        db.flush()
        staged = {"staged_title": title,
                  "staged_category": category or None,
                  "staged_machine_id": machine_id,
                  "staged_part_id": part_id,
                  "staged_role_scope": scope}
    else:
        # H1: re-upload = new revision, but a PENDING upload must
        # not change the live approved revision's title/category/
        # scope/machine/part/is_active (that widened access to the
        # current rev pre-approval). Stage on the version; approve
        # applies it in the approve transaction. Unsupplied fields
        # stage the current live value (no change on approve).
        staged = {
            "staged_title": title,
            "staged_category": category or doc.category,
            "staged_machine_id": machine_id
            if machine_id is not None else doc.machine_id,
            "staged_part_id": part_id
            if part_id is not None else doc.part_id,
            "staged_role_scope": scope}
    if db.query(SopVersion.id).filter_by(
            sop_document_id=doc.id, rev_code=rev_code).first():
        raise SopError(409, "CONFLICT",
                       f"Revision {rev_code} already exists for "
                       f"{doc_code}")
    text, page_count, parser = extract_pdf_text(data)
    if not page_count and len(text.strip()) >= MIN_CHARS_PER_PAGE:
        raise SopError(422, "VALIDATION_ERROR",
                       "PDF has no readable pages")
    if page_count and page_count > MAX_PDF_PAGES:
        raise SopError(422, "VALIDATION_ERROR",
                       f"SOP PDF exceeds the {MAX_PDF_PAGES}-page "
                       "limit")
    if len(text) > MAX_EXTRACTED_CHARS:
        raise SopError(422, "VALIDATION_ERROR",
                       "SOP PDF extracted text exceeds the "
                       f"{MAX_EXTRACTED_CHARS}-character limit")
    density = (len(text.strip()) / page_count) if page_count else \
        (len(text.strip()) or 0)
    status = "PENDING"
    if density < MIN_CHARS_PER_PAGE:
        ocr_text = _try_local_ocr(data)
        if ocr_text and len(ocr_text.strip()) >= MIN_CHARS_PER_PAGE:
            text, parser = ocr_text, "OCR"
        else:
            # Scanned/empty: park for human OCR check. The extracted
            # text (if any) is kept for review but NEVER indexed.
            status = "OCR_CHECK"
    version_id = uuid.uuid4()
    rel = f"sop_vault/{doc.id}/{version_id}.pdf"
    dest = _storage_root() / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    version = SopVersion(
        id=version_id, sop_document_id=doc.id, rev_code=rev_code,
        status=status, file_path=rel,
        sha256=hashlib.sha256(data).hexdigest(),
        page_count=int(page_count or 0), parser=parser,
        extracted_text=text or None, uploaded_by=user.id, **staged)
    db.add(version)
    try:
        db.flush()
    except Exception:
        # Concurrent duplicate rev race: no orphan PDF on disk.
        db.rollback()
        try:
            dest.unlink(missing_ok=True)
        except OSError:
            pass
        raise SopError(409, "CONFLICT",
                       f"Revision {rev_code} already exists for "
                       f"{doc_code} (concurrent upload)")
    return doc, version



def unlink_version_file(version) -> None:
    """Best-effort removal of a version's stored PDF (orphan
    cleanup after a failed commit). Path must stay under root."""
    try:
        root = _storage_root().resolve()
        path = (root / version.file_path).resolve()
        if root in path.parents:
            path.unlink(missing_ok=True)
    except Exception:
        pass


def resolve_ocr_sop(db, user, version_id, extracted_text=None,
                    override=False):
    """QM resolves OCR_CHECK -> PENDING.

    Either QM supplies the manually verified text, or explicitly
    overrides the low-density park (scanned SOP whose content QM
    reviewed visually). Neither => 422, stays OCR_CHECK. Approve
    (four-eyes) still gates indexing afterwards. Caller commits.
    """
    version = db.query(SopVersion).filter_by(id=version_id).first()
    if version is None:
        raise SopError(404, "NOT_FOUND", "SOP version not found")
    if version.status != "OCR_CHECK":
        raise SopError(409, "CONFLICT",
                       f"Version is {version.status}, not OCR_CHECK")
    text = (extracted_text or "").strip()
    if text:
        if len(text) < MIN_CHARS_PER_PAGE:
            raise SopError(
                422, "VALIDATION_ERROR",
                "extracted_text is too short to resolve OCR_CHECK")
        if len(text) > MAX_EXTRACTED_CHARS:
            raise SopError(422, "VALIDATION_ERROR",
                           "extracted_text exceeds the size limit")
        version.extracted_text = text
        # ck_sop_version_parser allows PYPDF/OCR/FALLBACK only;
        # QM-verified text is human OCR for provenance purposes.
        version.parser = "OCR"
    elif override:
        pass  # keep original parser; status move is the override
    else:
        raise SopError(
            422, "VALIDATION_ERROR",
            "Supply extracted_text or override=true to resolve "
            "OCR_CHECK")
    version.status = "PENDING"
    doc = db.query(SopDocument).filter_by(
        id=version.sop_document_id).first()
    db.flush()
    return doc, version


def approve_sop(db, user, version_id):
    """QM four-eyes approve: archive prior APPROVED, enqueue the
    index event in the same transaction. Caller commits."""
    version = db.query(SopVersion).filter_by(id=version_id).first()
    if version is None:
        raise SopError(404, "NOT_FOUND", "SOP version not found")
    if version.uploaded_by == user.id:
        raise SopError(403, "FORBIDDEN",
                       "Four-eyes: the uploader cannot approve "
                       "their own SOP revision")
    if version.status == "OCR_CHECK":
        raise SopError(409, "CONFLICT",
                       "Version is OCR_CHECK (near-zero extracted "
                       "text); resolve OCR before approval")
    if version.status != "PENDING":
        raise SopError(409, "CONFLICT",
                       f"Version is {version.status}, not PENDING")
    doc = db.query(SopDocument).filter_by(
        id=version.sop_document_id).first()
    db.query(SopVersion).filter(
        SopVersion.sop_document_id == doc.id,
        SopVersion.status == "APPROVED",
        SopVersion.id != version.id).update({"status": "ARCHIVED"})
    version.status = "APPROVED"
    version.approved_by = user.id
    # H1: staged routing metadata goes live only now, atomically
    # with the rev swap. Legacy versions (staged NULL) keep the
    # document metadata as-is.
    scope_changed = bool(version.staged_role_scope) and \
        version.staged_role_scope != doc.role_scope
    if version.staged_title:
        doc.title = version.staged_title
    if version.staged_category is not None:
        doc.category = version.staged_category
    if version.staged_machine_id is not None:
        doc.machine_id = version.staged_machine_id
    if version.staged_part_id is not None:
        doc.part_id = version.staged_part_id
    if version.staged_role_scope:
        doc.role_scope = version.staged_role_scope
    doc.is_active = True
    # Same-transaction outbox (no dedupe loss, no worker race): a
    # PENDING row for this document already covers the swap — but a
    # scope change always enqueues its own reindex so the indexed
    # role_scope can never lag the approved scope.
    pending = db.query(AiIndexOutbox.id).filter_by(
        entity_type="sop_document", entity_id=str(doc.id),
        status="PENDING").first()
    if pending is None or scope_changed:
        db.add(AiIndexOutbox(
            event_type="SOP_APPROVED", entity_type="sop_document",
            entity_id=str(doc.id), status="PENDING",
            payload={"source_id": str(doc.id),
                     "version_id": str(version.id),
                     "scope_changed": scope_changed}))
    db.flush()
    return doc, version


def _can_view_doc(user, doc) -> bool:
    """Metadata visibility. Decision (role_scope bypass fix):
    QE/QM/Admin see every document's METADATA (doc_code, title,
    version list, staged scope) so the pending-approval queue is
    workable, but role_scope governs CONTENT for everyone —
    chunk preview and PDF download require the caller's role in
    the effective scope, privileged or not. A store-only SOP's
    content is therefore not readable by QE/QM/Admin merely by
    privilege; whoever must review content before approval has
    to be in the staged scope (the upload default includes
    QE/QM/Admin). Approval authority itself stays role-based
    (QM four-eyes in approve_sop, not scope-gated), so the QM
    approve flow for in-scope SOPs is unchanged."""
    roles = set(user_role_codes(user))
    if roles & set(PRIVILEGED_VIEW_ROLES):
        return True
    return any(f",{r}," in doc.role_scope for r in roles)


def _effective_scope(doc, version) -> str:
    """Scope that governs a version's content: a not-yet-approved
    version carries its staged scope; the APPROVED (live) version
    is governed by the document scope applied at approval."""
    if version is not None and version.status != "APPROVED" \
            and version.staged_role_scope:
        return version.staged_role_scope
    return doc.role_scope


def _can_view_content(user, doc, version=None) -> bool:
    scope = _effective_scope(doc, version)
    return any(f",{r}," in scope
               for r in set(user_role_codes(user)))


def _version_dict(v, chunk_count=None, chunk_preview=None,
                  content_visible=True):
    return {"id": str(v.id), "rev_code": v.rev_code,
            "chunk_count": chunk_count,
            "chunk_preview": chunk_preview or [],
            "status": v.status, "sha256": v.sha256,
            "page_count": v.page_count, "parser": v.parser,
            "uploaded_by": str(v.uploaded_by),
            "approved_by": str(v.approved_by) if v.approved_by
            else None,
            "staged_title": v.staged_title,
            "staged_category": v.staged_category,
            "staged_machine_id": str(v.staged_machine_id)
            if v.staged_machine_id else None,
            "staged_part_id": str(v.staged_part_id)
            if v.staged_part_id else None,
            "staged_role_scope": [r for r in
                                  (v.staged_role_scope or "")
                                  .split(",") if r],
            # No dead/leaking download link for out-of-scope
            # content (download_sop 404s it anyway).
            "download_route": (
                f"/api/v1/ai/sop-vault/{v.id}/download"
                if content_visible else None)}


def retire_sop(db, user, version_id):
    """QM withdraws a version: APPROVED/PENDING/OCR_CHECK ->
    ARCHIVED/REJECTED, enqueue reindex so corpus drops it.
    Caller commits. Frees rev_code reuse for OCR_CHECK/PENDING
    by suffixing? No: rev stays burned for audit, but document
    can receive a new rev immediately."""
    version = db.query(SopVersion).filter_by(id=version_id).first()
    if version is None:
        raise SopError(404, "NOT_FOUND", "SOP version not found")
    if version.status in ("ARCHIVED", "REJECTED"):
        raise SopError(409, "CONFLICT", f"Version already {version.status}")
    doc = db.query(SopDocument).filter_by(
        id=version.sop_document_id).first()
    was_approved = version.status == "APPROVED"
    version.status = "ARCHIVED" if was_approved else "REJECTED"
    if was_approved:
        db.add(AiIndexOutbox(
            event_type="SOP_RETIRED", entity_type="sop_document",
            entity_id=str(doc.id), status="PENDING",
            payload={"source_id": str(doc.id),
                     "version_id": str(version.id)}))
    db.flush()
    return doc, version


def list_sop_vault(db, user):
    """Role-filtered listing. INSPECTOR/STORE_RECEIVER see only
    APPROVED versions of docs whose role_scope includes them, and
    docs with no approved version are hidden entirely. Privileged
    roles see all metadata (pending queue) but chunk preview /
    count / download_route only when their role is in scope."""
    roles = set(user_role_codes(user))
    privileged = bool(roles & set(PRIVILEGED_VIEW_ROLES))
    out = []
    docs = (db.query(SopDocument).filter_by(is_active=True)
            .order_by(SopDocument.doc_code).all())
    for doc in docs:
        if not _can_view_doc(user, doc):
            continue
        versions = [v for v in doc.versions
                    if privileged or v.status == "APPROVED"]
        if not privileged and not versions:
            continue
        # Indexed chunks for the current approved rev (honest None
        # until the outbox worker has indexed it).
        indexed_chunks = []
        ai_doc = (db.query(AiDocument)
                  .filter_by(source_type="SOP", source_id=str(doc.id),
                             is_current=True).first())
        _approved = next((v for v in versions
                          if v.status == "APPROVED"), None)
        if ai_doc is not None and _approved is not None \
                and ai_doc.rev_code != _approved.rev_code:
            ai_doc = None  # stale rev preview under new rev label
        if ai_doc is not None:
            indexed_chunks = (db.query(AiChunk)
                              .filter_by(document_id=ai_doc.id)
                              .order_by(AiChunk.chunk_idx).all())
        out.append({
            "id": str(doc.id), "doc_code": doc.doc_code,
            "title": doc.title, "category": doc.category,
            "machine_id": str(doc.machine_id) if doc.machine_id
            else None,
            "part_id": str(doc.part_id) if doc.part_id else None,
            "role_scope": [r for r in doc.role_scope.split(",") if r],
            "internal_route": f"/sop-vault?doc={doc.id}",
            "versions": [_version_dict(
                v,
                chunk_count=(
                    len(indexed_chunks)
                    if v.status == "APPROVED"
                    and _can_view_content(user, doc, v) else None),
                chunk_preview=(
                    [c.text[:280] for c in indexed_chunks[:3]]
                    if v.status == "APPROVED"
                    and _can_view_content(user, doc, v) else []),
                content_visible=_can_view_content(user, doc, v))
                for v in versions]})
    return out


def download_sop(db, user, version_id):
    """(bytes, filename) after role + sha256 verification.
    Non-visible versions are 404 (existence is not leaked)."""
    version = db.query(SopVersion).filter_by(id=version_id).first()
    if version is None:
        raise SopError(404, "NOT_FOUND", "SOP version not found")
    doc = db.query(SopDocument).filter_by(
        id=version.sop_document_id).first()
    roles = set(user_role_codes(user))
    privileged = bool(roles & set(PRIVILEGED_VIEW_ROLES))
    # Content honours role_scope for privileged roles too (see
    # _can_view_doc decision): metadata queue yes, out-of-scope
    # PDF no. Pending download = in-scope privileged review only.
    if doc is None or not doc.is_active or not _can_view_doc(user, doc) \
            or not _can_view_content(user, doc, version) \
            or (not privileged and version.status != "APPROVED"):
        raise SopError(404, "NOT_FOUND", "SOP version not found")
    # Path traversal guard: stored key must stay under STORAGE_DIR.
    root = _storage_root().resolve()
    path = (root / version.file_path).resolve()
    if root not in path.parents or not path.is_file():
        raise SopError(404, "NOT_FOUND", "SOP file missing")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != version.sha256:
        raise SopError(409, "CONFLICT",
                       "Stored SOP file failed sha256 verification")
    return data, f"{doc.doc_code}-{version.rev_code}.pdf"
