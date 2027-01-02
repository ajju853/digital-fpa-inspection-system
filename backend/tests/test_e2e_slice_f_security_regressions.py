"""Slice F (security/data-integrity/perf) regressions.

Each test pins a bug confirmed by probe before the fix:
- chunked oversized body executed the handler before the 413;
- PDF active-content names hex-encoded (/Open#41ction) and hidden
  in object streams passed validate_pdf_bytes;
- one sparse far-away XLSX cell (XFD1048576) made bulk-import
  parse iterate the whole grid;
- reports/SQM formula guards missed DEL/BOM prefixes;
- storage_path("") resolved to the storage root itself, and
  several downloads joined object keys without the traversal guard;
- stored download filenames were interpolated into
  Content-Disposition unsanitized.
"""
import asyncio
import io
from pathlib import Path
import zipfile
import zlib

import pytest
from openpyxl import Workbook

from app.bulk_import import parse_upload
from app.deps import ApiError
from app.main import BodySizeLimitMiddleware
from app.reports import _safe
from app.routers_master import storage_path
from app.security import safe_download_filename
from app.sqm_service import csv_safe
from app.upload_validation import InvalidUploadError, validate_pdf_bytes


# ---------------- body-size middleware ----------------

def _run_middleware(chunks, limit=100):
    called = []

    async def app(scope, receive, send):
        body = b""
        while True:
            message = await receive()
            if message["type"] == "http.request":
                body += message.get("body") or b""
                if not message.get("more_body"):
                    break
        called.append(body)
        await send({"type": "http.response.start", "status": 201,
                    "headers": []})
        await send({"type": "http.response.body", "body": b"{}"})

    messages = [{"type": "http.request", "body": chunk,
                 "more_body": index < len(chunks) - 1}
                for index, chunk in enumerate(chunks)]
    sent = []

    async def receive():
        return messages.pop(0)

    async def send(message):
        sent.append(message)

    asyncio.run(BodySizeLimitMiddleware(app, max_bytes=limit)(
        {"type": "http", "path": "/api/v1/users", "headers": []},
        receive, send))
    return called, sent


def test_chunked_oversized_body_never_reaches_handler():
    called, sent = _run_middleware([b"x" * 80, b"y" * 80])
    assert called == []  # no side effects behind a 413
    assert sent[0]["status"] == 413


def test_body_at_limit_reaches_handler_intact():
    called, sent = _run_middleware([b"x" * 60, b"y" * 40])
    assert called == [b"x" * 60 + b"y" * 40]
    assert sent[0]["status"] == 201


# ---------------- PDF active content ----------------

def _pdf(catalog_extra=b"", extra_objects=()):
    objects = [b"<< /Type /Catalog /Pages 2 0 R " + catalog_extra + b" >>",
               b"<< /Type /Pages /Kids [] /Count 0 >>",
               *extra_objects]
    out = b"%PDF-1.7\n"
    offsets = []
    for index, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{index} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode()
    out += b"0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (b"trailer\n<< /Size " + str(len(objects) + 1).encode()
            + b" /Root 1 0 R >>\nstartxref\n" + str(xref).encode()
            + b"\n%%EOF")
    return out


@pytest.mark.parametrize("body", [
    b"/Open#41ction 3 0 R",
    b"/#41A << /O << /S /JavaScript >> >>",
    b"/Names << /Embedded#46iles <<>> >>",
    b"/AcroForm << /X#46A 3 0 R >>",
])
def test_pdf_hex_encoded_active_names_rejected(body):
    with pytest.raises(InvalidUploadError):
        validate_pdf_bytes(_pdf(body))


def test_pdf_plain_certificate_still_accepted():
    validate_pdf_bytes(_pdf(b"/Metadata 3 0 R"))


def test_pdf_active_content_in_object_stream_rejected():
    inner = b"3 0 << /Type /Action /S /JavaScript /JS (app.alert(1)) >>"
    stream = zlib.compress(inner)
    objstm = (b"<< /Type /ObjStm /N 1 /First 4 /Filter /FlateDecode "
              b"/Length " + str(len(stream)).encode() + b" >>\nstream\n"
              + stream + b"\nendstream")
    with pytest.raises(InvalidUploadError):
        validate_pdf_bytes(_pdf(extra_objects=[objstm]))


def test_pdf_benign_object_stream_accepted():
    inner = b"3 0 << /Title (Calibration certificate) >>"
    stream = zlib.compress(inner)
    objstm = (b"<< /Type /ObjStm /N 1 /First 4 /Filter /FlateDecode "
              b"/Length " + str(len(stream)).encode() + b" >>\nstream\n"
              + stream + b"\nendstream")
    validate_pdf_bytes(_pdf(extra_objects=[objstm]))


# ---------------- XLSX sparse dimension ----------------

def test_xlsx_sparse_far_cell_rejected_fast():
    wb = Workbook()
    ws = wb.active
    ws.append(["machine_code", "machine_name", "production_area"])
    ws.append(["M-1", "Machine", "MOULDING"])
    ws["XFD1048576"] = "x"
    buf = io.BytesIO()
    wb.save(buf)
    with pytest.raises(ApiError) as excinfo:
        parse_upload("machines", "x.xlsx", buf.getvalue())
    assert excinfo.value.status_code == 422


def test_xlsx_normal_file_still_parses():
    wb = Workbook()
    ws = wb.active
    ws.append(["machine_code", "machine_name", "production_area"])
    ws.append(["M-1", "Machine", "MOULDING"])
    buf = io.BytesIO()
    wb.save(buf)
    rows = parse_upload("machines", "x.xlsx", buf.getvalue())
    assert len(rows) == 1 and rows[0]["data"]["machine_code"] == "M-1"


# ---------------- formula injection guards ----------------

@pytest.mark.parametrize("value", ["\ufeff=cmd", "\x7f=cmd", "\x01=cmd",
                                   " =cmd", "\t=cmd", "\r=cmd"])
def test_formula_guards_cover_control_prefixes(value):
    assert _safe(value).startswith("'")
    assert csv_safe(value).startswith("'")


def test_formula_guards_leave_normal_text():
    assert _safe("Machine-1") == "Machine-1"
    assert csv_safe("Machine-1") == "Machine-1"


# ---------------- storage path / download filename ----------------

@pytest.mark.parametrize("key", ["", ".", "..", "../secret",
                                 "/etc/passwd", "a/../../secret",
                                 "a\\..\\..\\secret"])
def test_storage_path_rejects_root_and_escapes(key):
    with pytest.raises(ValueError):
        storage_path(key)


def test_storage_path_accepts_normal_key():
    # as_posix: Windows storage_path returns backslash separators.
    assert Path(storage_path("inspections/abc/photo.jpg")).as_posix(
    ).endswith("inspections/abc/photo.jpg")


@pytest.mark.parametrize("name,expected", [
    ('cert";\r\nX-Evil: 1.pdf', "cert____X-Evil__1.pdf"),
    ("../../etc/passwd", "etc_passwd"),
    ("", "download"),
    (None, "download"),
    ("normal-cert_1.pdf", "normal-cert_1.pdf"),
])
def test_safe_download_filename(name, expected):
    assert safe_download_filename(name) == expected
