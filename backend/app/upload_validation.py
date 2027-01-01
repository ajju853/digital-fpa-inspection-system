"""Upload content validation + metadata stripping.

SEC-FPA-012 (Pillow CVE-2026-137940): the CVE needs a crafted TIFF
decoding to a mode-I image *and* an ``ImageMath`` divide/modulo by -1.
Neither is reachable here: the allowlist below is JPEG/PNG/WebP only
(magic bytes are checked *before* Pillow sees the file, so TIFF bytes
are rejected without ever reaching a Pillow decoder), and no code in
this service calls ``ImageMath``. No fixed Pillow release is published
yet (13.0.0 is latest; fix announced for 13.1.0) — see
docs/DEPENDENCY-AUDIT.md for the waiver and re-check gate.

SEC-FPA-014 (EXIF/GPS): every image ingest goes through
``sanitize_image_bytes``. Validation is three checks (magic must match
the *declared* type, Pillow must identify that same format, Pillow
must fully decode it under a pixel cap). Then, if the file carries
any metadata segment/chunk (EXIF incl. GPS, XMP, IPTC, PNG text,
comments, ...) or trailing bytes after the image end (polyglot
smuggling), it is re-encoded from decoded pixels in the same format,
which drops all metadata. EXIF orientation is applied to the pixels
first so evidence does not rotate sideways once the tag is gone.
JPEG re-encode reuses the original quantization tables and chroma
subsampling; PNG is lossless; WebP stays lossless if the source was
lossless, else quality 95. A file with no metadata and no trailing
bytes is stored bit-identical: zero quality loss and the stored
sha256 still matches the bytes the client uploaded.

SEC-FPA-029 (gauge certificates): PDFs get structural validation in
``validate_pdf_bytes`` — header version, ``%%EOF``/``startxref``
trailer pointing at a real xref, a document catalog, and rejection of
active content (JavaScript/OpenAction/embedded files) and encrypted
files — instead of the old ``%PDF-`` magic-only check.
"""
import io
import re
import struct
import warnings

from PIL import Image, ImageOps
from PIL.JpegImagePlugin import get_sampling

# 10 MB upload cap, but a highly compressible image can still declare
# enormous dimensions. 64 MP covers current phone cameras (<=48 MP)
# with headroom while bounding decode memory (~256 MB RGBA worst case,
# transiently, for a single upload).
MAX_IMAGE_PIXELS = 64_000_000
# Animated PNG/WebP: frame count and total decoded pixels are
# capped too — 64MP x 1000 frames is a decode-memory DoS the
# per-frame cap alone never bounded.
MAX_IMAGE_FRAMES = 100

_MAGIC = {
    "image/jpeg": lambda c: c[:3] == b"\xff\xd8\xff",
    "image/png": lambda c: c[:8] == b"\x89PNG\r\n\x1a\n",
    "image/webp": lambda c: c[:4] == b"RIFF" and c[8:12] == b"WEBP",
}
_PIL_FORMAT = {"image/jpeg": "JPEG", "image/png": "PNG",
               "image/webp": "WEBP"}

IMAGE_TYPES = tuple(_MAGIC)


class InvalidUploadError(ValueError):
    """Raised with a client-safe reason when upload bytes are rejected."""


class InvalidImageError(InvalidUploadError):
    """Raised with a client-safe reason when image bytes are rejected."""


def validate_image_bytes(content: bytes, declared_type: str) -> None:
    """Raise InvalidImageError unless ``content`` is a decodable image
    of exactly ``declared_type``. Magic bytes are checked before
    Pillow is invoked, so non-allowlisted formats (TIFF, GIF, BMP...)
    never reach a Pillow decoder (SEC-FPA-012)."""
    magic = _MAGIC.get(declared_type)
    if magic is None:
        raise InvalidImageError(f"unsupported image type {declared_type!r}")
    if not content or not magic(content):
        raise InvalidImageError(
            "file content does not match its declared image type")
    try:
        with warnings.catch_warnings():
            # Pillow warns (not errors) past its own pixel threshold;
            # our explicit cap below is the decision, so silence it.
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(content)) as img:
                if img.format != _PIL_FORMAT[declared_type]:
                    raise InvalidImageError(
                        "file content does not match its declared image type")
                width, height = img.size
                if width <= 0 or height <= 0 or \
                        width * height > MAX_IMAGE_PIXELS:
                    raise InvalidImageError(
                        f"image dimensions {width}x{height} exceed the "
                        f"{MAX_IMAGE_PIXELS}-pixel limit")
                n_frames = int(getattr(img, "n_frames", 1) or 1)
                if n_frames > MAX_IMAGE_FRAMES or \
                        width * height * n_frames > MAX_IMAGE_PIXELS:
                    raise InvalidImageError(
                        f"animated image with {n_frames} frames "
                        f"exceeds the {MAX_IMAGE_FRAMES}-frame / "
                        f"{MAX_IMAGE_PIXELS}-total-pixel limit")
                img.verify()
            # verify() leaves the image unusable; reopen and decode
            # fully so truncated/corrupt payloads are caught here,
            # not later when the evidence is viewed.
            with Image.open(io.BytesIO(content)) as img:
                img.load()
    except InvalidImageError:
        raise
    except Exception:
        raise InvalidImageError(
            "file content is not a decodable image of the declared type")


# ---------------- metadata detection (SEC-FPA-014) ----------------
# Segments/chunks that carry no identifying metadata and may stay:
# JPEG APP0 (JFIF density), APP2 (ICC colour profile), APP14 (Adobe
# colour transform). Everything else application/comment segment
# (APP1 EXIF/XMP, APP13 IPTC, COM, ...) forces a re-encode.
_JPEG_KEEP_APP = {0xE0, 0xE2, 0xEE}
# PNG chunks that are pure rendering parameters. Text (tEXt/zTXt/
# iTXt), eXIf, tIME and any unknown ancillary chunk force re-encode.
_PNG_KEEP = {b"IHDR", b"PLTE", b"tRNS", b"IDAT", b"IEND", b"iCCP",
             b"gAMA", b"cHRM", b"sRGB", b"sBIT", b"bKGD", b"hIST",
             b"pHYs", b"sPLT", b"acTL", b"fcTL", b"fdAT"}
_WEBP_DROP = {b"EXIF", b"XMP "}
# Rendering chunks that may stay bit-identical; any other chunk
# (unknown/private metadata carriers) forces a re-encode, mirroring
# the PNG allowlist — previously only EXIF/XMP were dropped and an
# unknown chunk rode through untouched.
_WEBP_KEEP = {b"VP8 ", b"VP8L", b"VP8X", b"ANIM", b"ANMF",
              b"ALPH", b"ICCP"}


def _jpeg_needs_sanitize(content: bytes) -> bool:
    # EOI must be the final two bytes; anything after it is trailing
    # (polyglot) data. Entropy data byte-stuffs 0xFF, so a raw
    # FF D9 only occurs as a real marker.
    if not content.endswith(b"\xff\xd9"):
        return True
    pos = 2  # skip SOI
    while pos + 4 <= len(content):
        if content[pos] != 0xFF:
            return True  # malformed segment walk: re-encode decides
        marker = content[pos + 1]
        if marker == 0xDA:  # SOS: entropy data follows; done walking
            return False
        if marker == 0xD9:  # EOI before SOS (no image data)
            return True
        length = struct.unpack(">H", content[pos + 2:pos + 4])[0]
        if length < 2:
            return True
        if 0xE0 <= marker <= 0xEF and marker not in _JPEG_KEEP_APP:
            return True
        if marker == 0xFE:  # COM comment
            return True
        pos += 2 + length
    return True


def _png_needs_sanitize(content: bytes) -> bool:
    pos = 8
    while pos + 8 <= len(content):
        length = struct.unpack(">I", content[pos:pos + 4])[0]
        chunk = content[pos + 4:pos + 8]
        if chunk not in _PNG_KEEP:
            return True
        pos += 12 + length  # length + type + data + CRC
        if chunk == b"IEND":
            return pos != len(content)  # trailing bytes after IEND
    return True


def _webp_chunks(content: bytes):
    pos = 12
    while pos + 8 <= len(content):
        chunk = content[pos:pos + 4]
        length = struct.unpack("<I", content[pos + 4:pos + 8])[0]
        yield chunk, content[pos + 8:pos + 8 + length]
        pos += 8 + length + (length % 2)
    return pos


def _webp_needs_sanitize(content: bytes) -> bool:
    riff_size = struct.unpack("<I", content[4:8])[0] + 8
    if riff_size != len(content):
        return True  # trailing/truncated RIFF payload
    return any(chunk in _WEBP_DROP or chunk not in _WEBP_KEEP
               for chunk, _ in _webp_chunks(content))


_NEEDS_SANITIZE = {"image/jpeg": _jpeg_needs_sanitize,
                   "image/png": _png_needs_sanitize,
                   "image/webp": _webp_needs_sanitize}


def _reencode(content: bytes, declared_type: str) -> bytes:
    fmt = _PIL_FORMAT[declared_type]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", Image.DecompressionBombWarning)
        with Image.open(io.BytesIO(content)) as img:
            img.load()
            # Capture encoder parameters that preserve quality/colour
            # before transposing (transpose returns a fresh image
            # without the JPEG quantization tables).
            icc = img.info.get("icc_profile")
            dpi = img.info.get("dpi")
            transparency = img.info.get("transparency")
            save_kwargs: dict = {}
            if declared_type == "image/jpeg":
                if getattr(img, "quantization", None):
                    save_kwargs["qtables"] = img.quantization
                    save_kwargs["subsampling"] = get_sampling(img)
                else:  # pragma: no cover - Pillow always sets these
                    save_kwargs["quality"] = 95
                if img.info.get("progressive"):
                    save_kwargs["progressive"] = True
            elif declared_type == "image/webp":
                lossless = any(c == b"VP8L"
                               for c, _ in _webp_chunks(content))
                if lossless:
                    save_kwargs["lossless"] = True
                else:
                    save_kwargs["quality"] = 95
            if icc:
                save_kwargs["icc_profile"] = icc
            if dpi and declared_type != "image/webp":
                save_kwargs["dpi"] = dpi
            if transparency is not None and declared_type == "image/png":
                save_kwargs["transparency"] = transparency

            frames = []
            durations = []
            n_frames = getattr(img, "n_frames", 1)
            if n_frames > MAX_IMAGE_FRAMES:
                raise InvalidImageError(
                    f"animated image exceeds the "
                    f"{MAX_IMAGE_FRAMES}-frame limit")
            for index in range(n_frames):
                img.seek(index)
                frame = ImageOps.exif_transpose(img) \
                    if index == 0 else img.copy()
                frame.info = {}  # nothing metadata-bearing survives
                frames.append(frame)
                durations.append(img.info.get("duration", 0))
            out = io.BytesIO()
            if len(frames) > 1:
                frames[0].save(out, fmt, save_all=True,
                               append_images=frames[1:],
                               duration=durations,
                               loop=img.info.get("loop", 0),
                               **save_kwargs)
            else:
                # Explicit empty exif/comment: Pillow otherwise copies
                # them back out of img.info on JPEG save.
                if declared_type == "image/jpeg":
                    save_kwargs.update(exif=b"", comment=b"")
                frames[0].save(out, fmt, **save_kwargs)
    result = out.getvalue()
    # The re-encoded bytes must pass the same gate as any upload and
    # must now be metadata-free; fail closed rather than store
    # something the strip did not actually clean.
    validate_image_bytes(result, declared_type)
    if _NEEDS_SANITIZE[declared_type](result):
        raise InvalidImageError("image metadata could not be stripped")
    return result


def sanitize_image_bytes(content: bytes, declared_type: str) -> bytes:
    """Validate an image upload and return the bytes to store:
    metadata-free (EXIF/GPS/XMP/text/comments stripped via re-encode
    in the same format) with orientation applied. Clean files are
    returned bit-identical. Raises InvalidImageError on rejection."""
    validate_image_bytes(content, declared_type)
    if not _NEEDS_SANITIZE[declared_type](content):
        return content
    try:
        return _reencode(content, declared_type)
    except InvalidImageError:
        raise
    except Exception:
        raise InvalidImageError(
            "file content is not a decodable image of the declared type")


# ---------------- PDF structural validation (SEC-FPA-029) ----------------
_PDF_HEADER = re.compile(rb"%PDF-(1\.[0-7]|2\.0)[\r\n]")
_PDF_ACTIVE = (b"/JavaScript", b"/JS", b"/OpenAction", b"/AA",
               b"/EmbeddedFile", b"/EmbeddedFiles", b"/Launch",
               b"/RichMedia", b"/XFA", b"/URI", b"/SubmitForm",
               b"/GoToR", b"/EF", b"/AF")
_PDF_NAME = re.compile(rb"/[^\s<>\[\]{}/%()]*")
_PDF_HEX_ESCAPE = re.compile(rb"#([0-9A-Fa-f]{2})")
# Object streams hold whole dictionaries (catalog included) inside a
# usually-Flate stream body, invisible to the dictionary scan below.
# Decompress and scan them, bounded so a crafted ObjStm cannot expand
# without limit (certificates are <=10 MB on the wire).
_MAX_OBJSTM_DECOMPRESSED = 20 * 1024 * 1024


def _normalize_pdf_names(data: bytes) -> bytes:
    """Decode #xx hex escapes inside PDF name objects.

    /Open#41ction IS /OpenAction to every PDF reader; scanning only
    the literal spelling let hex-encoded active-content names (and
    /Encrypt) straight through. Only name tokens are rewritten, so
    literal strings containing '#41' are untouched."""
    def decode(match):
        return _PDF_HEX_ESCAPE.sub(
            lambda m: bytes([int(m.group(1), 16)]), match.group(0))
    return _PDF_NAME.sub(decode, data)


def _pdf_object_stream_bodies(content: bytes) -> list[bytes]:
    """Decompressed bodies of every /ObjStm stream (fail closed).

    An ObjStm whose filter we cannot decode (anything but plain
    FlateDecode / unfiltered) is rejected rather than waved through
    unscanned: its dictionaries could carry the catalog's
    /OpenAction where the plain dictionary scan cannot see it."""
    import zlib
    bodies = []
    total = 0
    # \b so the "stream" inside "endstream" is not a second match.
    for match in re.finditer(rb"\bstream\r?\n", content):
        # The stream dictionary is the text since the previous
        # object/stream ended (nested << >> included).
        boundary = max(content.rfind(b"endstream", 0, match.start()),
                       content.rfind(b"endobj", 0, match.start()))
        header = _normalize_pdf_names(
            content[boundary + 1:match.start()])
        if b"/ObjStm" not in header:
            continue
        end = content.find(b"endstream", match.end())
        if end < 0:
            raise InvalidUploadError("PDF object stream is truncated")
        # /Length is authoritative: stripping trailing CR/LF bytes
        # instead can eat compressed-data bytes that happen to be
        # 0x0A/0x0D and corrupt the stream.
        length_match = re.search(rb"/Length\s+(\d+)(?!\s+\d+\s+R)",
                                 header)
        if length_match:
            length = int(length_match.group(1))
            raw = content[match.end():match.end() + length]
            if len(raw) != length:
                raise InvalidUploadError(
                    "PDF object stream is truncated")
        else:
            raw = content[match.end():end]
            if raw.endswith(b"\r\n"):
                raw = raw[:-2]
            elif raw.endswith(b"\n"):
                raw = raw[:-1]
        if b"/Filter" in header:
            if b"/FlateDecode" not in header or \
                    header.count(b"/Filter") != 1 or \
                    re.search(rb"/Filter\s*\[", header):
                raise InvalidUploadError(
                    "PDF object stream uses an unsupported filter and "
                    "cannot be verified")
            try:
                body = zlib.decompressobj().decompress(
                    raw, _MAX_OBJSTM_DECOMPRESSED + 1)
            except Exception:
                raise InvalidUploadError(
                    "PDF object stream cannot be decoded")
        else:
            body = raw
        total += len(body)
        if total > _MAX_OBJSTM_DECOMPRESSED:
            raise InvalidUploadError(
                "PDF object streams expand beyond the verifiable limit")
        bodies.append(body)
    return bodies



def _pdf_without_verified_streams(content: bytes) -> bytes:
    """Content with only *verified* stream bodies blanked.

    The old regex blanked everything between any ``stream`` and the
    next ``endstream`` — an attacker planted a fake ``stream`` token
    in a string/comment before a real /OpenAction dictionary and a
    fake ``endstream`` after it, hiding active content from the
    scan. A body is blanked only when the preceding dictionary
    declares /Length N and ``endstream`` follows exactly N bytes
    later (optional EOL); anything else stays in the scan
    (fail closed: an unverifiable stream is scanned, not trusted).
    """
    out = bytearray(content)
    for match in re.finditer(rb"\bstream\r?\n", content):
        boundary = max(content.rfind(b"endobj", 0, match.start()),
                       content.rfind(b"endstream", 0, match.start()))
        header = content[boundary + 1:match.start()]
        if b"<<" not in header or b">>" not in header:
            continue
        length_match = re.search(
            rb"/Length\s+(\d+)(?!\s+\d+\s+R)", header)
        if length_match:
            length = int(length_match.group(1))
        else:
            # Indirect /Length N G R: resolve the integer object.
            indirect = re.search(
                rb"/Length\s+(\d+)\s+(\d+)\s+R", header)
            if not indirect:
                continue
            obj = re.search(
                rb"(?m)^" + indirect.group(1) + rb"\s+"
                + indirect.group(2) + rb"\s+obj\s*(\d+)\s*endobj",
                content)
            if not obj:
                continue
            length = int(obj.group(1))
        start = match.end()
        end = start + length
        if end > len(content):
            continue
        tail = content[end:end + 16]
        if not re.match(rb"(?:\r\n|\n|\r)?endstream", tail):
            continue
        out[start:end] = b" " * length
    return bytes(out)


def validate_pdf_bytes(content: bytes) -> None:
    """Raise InvalidUploadError unless ``content`` is a structurally
    sound, non-encrypted PDF without active content. This is not a
    full PDF parser (none is bundled); it verifies the header
    version, the %%EOF/startxref trailer chain points at a real
    xref (table or stream) with a document catalog, and rejects
    script/action/attachment carriers a calibration certificate
    never legitimately contains."""
    if not content or not _PDF_HEADER.match(content):
        raise InvalidUploadError(
            "file content does not match its declared type")
    tail = content[-2048:]
    eof = tail.rfind(b"%%EOF")
    if eof < 0 or tail[eof + 5:].strip():
        raise InvalidUploadError("PDF is truncated or has trailing data")
    match = re.search(rb"startxref\s+(\d+)\s+%%EOF", tail)
    if not match:
        raise InvalidUploadError("PDF trailer is missing startxref")
    xref_offset = int(match.group(1))
    if xref_offset >= len(content):
        raise InvalidUploadError("PDF xref offset is out of range")
    at_xref = content[xref_offset:xref_offset + 64]
    if at_xref.startswith(b"xref"):
        # Classic table: trailer dictionary must reference the catalog.
        trailer = _normalize_pdf_names(content[xref_offset:])
        if b"trailer" not in trailer or b"/Root" not in trailer:
            raise InvalidUploadError("PDF trailer has no document catalog")
    elif re.match(rb"\d+\s+\d+\s+obj", at_xref):
        # Cross-reference stream (PDF 1.5+): its dictionary carries
        # /Type /XRef and /Root.
        header = _normalize_pdf_names(
            content[xref_offset:xref_offset + 4096])
        if b"/XRef" not in header or b"/Root" not in header:
            raise InvalidUploadError("PDF xref stream has no catalog")
    else:
        raise InvalidUploadError("PDF startxref does not point at an xref")
    # Scan dictionaries only: compressed stream bodies are binary and
    # could contain these byte sequences by chance (false reject),
    # while action/attachment dictionaries live outside streams —
    # except object streams, whose decompressed dictionaries are
    # scanned too. Name hex escapes are decoded first
    # (/Open#41ction == /OpenAction).
    dictionaries = _normalize_pdf_names(
        _pdf_without_verified_streams(content))
    for body in _pdf_object_stream_bodies(content):
        dictionaries += b"\n" + _normalize_pdf_names(body)
    if b"/Encrypt" in dictionaries:
        raise InvalidUploadError(
            "encrypted PDFs cannot be verified and are not accepted")
    for token in _PDF_ACTIVE:
        # Token must be a name object, not a substring of a longer
        # name (e.g. /JSON is not /JS).
        if re.search(re.escape(token) + rb"(?![A-Za-z0-9])", dictionaries):
            raise InvalidUploadError(
                "PDF contains active content (scripts/actions/"
                "attachments) and is not accepted as a certificate")
