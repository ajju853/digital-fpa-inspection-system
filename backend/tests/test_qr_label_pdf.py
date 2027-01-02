"""Regression: QR label PDFs must contain the actual scannable QR
graphic, not just the payload text.

Bug (Ajju screenshot, ASM-01): GET /machines/{id}/qr-label.pdf printed
code/name/area + payload text + scan hint with NO QR image, so the
printed label could not be scanned. The bulk A4 labels already drew
the QR widget; the single A6 label now shares that renderer.

QR modules are vector filled rects in the uncompressed content stream
(pageCompression=0), so a real QR shows up as hundreds of `re` ops;
a text-only label has ~0.
"""
import types
import uuid

from app.qr_labels import render_labels_pdf, render_single_label_pdf
from app.security import qr_payload
from tests.conftest import auth


def _pdf_text(pdf: bytes) -> bytes:
    """Raw PDF bytes + decoded content streams (bulk labels are
    pageCompression=1: ASCII85+Flate; single labels uncompressed)."""
    import base64 as _b64
    import re as _re
    import zlib as _zlib
    out = [pdf]
    for m in _re.finditer(rb"stream\r?\n(.*?)endstream", pdf, _re.S):
        raw = m.group(1).strip()
        if not raw:
            continue
        try:
            out.append(_zlib.decompress(_b64.a85decode(raw, adobe=True)))
        except Exception:
            pass
    return b"\n".join(out)

MIN_QR_RECTS = 150  # a 46-char payload QR has ~230 filled modules


def _machine(code="ASM-01"):
    return types.SimpleNamespace(
        code=code,
        name=f"{code} Machine [PLANT TO CONFIRM NAME]",
        area=types.SimpleNamespace(name="Assembly – Online Inspection"))


def test_single_label_pdf_contains_qr_graphic_and_payload():
    payload = qr_payload(uuid.uuid4())
    pdf = render_single_label_pdf(_machine(), payload)
    assert pdf.startswith(b"%PDF")
    assert payload.encode() in pdf
    assert b"ASM-01" in pdf
    assert pdf.count(b" re") >= MIN_QR_RECTS, (
        "single QR label has no QR graphic (text-only label regression)")


def test_bulk_labels_pdf_contains_qr_graphic_per_label():
    labels = [(_machine(f"MLD-{i:02d}"), qr_payload(uuid.uuid4()))
              for i in range(1, 9)]
    pdf = render_labels_pdf(labels)
    assert pdf.startswith(b"%PDF")
    text = _pdf_text(pdf)
    for _m, payload in labels:
        assert payload.encode() in text
    assert text.count(b" re") >= MIN_QR_RECTS * len(labels)


def test_qr_label_endpoint_pdf_contains_qr_graphic(client, tokens):
    areas = client.get("/api/v1/production-areas",
                       headers=auth(tokens, "qm01")).json()
    created = client.post("/api/v1/machines", headers=auth(tokens, "admin"),
                          json={"area_id": areas[0]["id"],
                                "code": f"QRL-{uuid.uuid4().hex[:8]}",
                                "name": "QR Label Regression Machine"})
    assert created.status_code == 201, created.text
    machine = created.json()
    assert machine["qr_payload"]

    # QR matrix No/No/View/Yes: QM may view QR data, not generate labels.
    assert client.get(f"/api/v1/machines/{machine['id']}/qr-label.pdf",
                      headers=auth(tokens, "qm01")).status_code == 403
    label = client.get(f"/api/v1/machines/{machine['id']}/qr-label.pdf",
                       headers=auth(tokens, "admin"))
    assert label.status_code == 200, label.text
    assert label.content.startswith(b"%PDF")
    assert machine["qr_payload"].encode() in label.content
    assert label.content.count(b" re") >= MIN_QR_RECTS, (
        "qr-label.pdf endpoint returned a text-only label with no QR")
