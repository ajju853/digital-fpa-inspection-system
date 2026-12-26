"""Upload content validation (FPA-QA-011).

Magic bytes alone are not enough: a PNG declared as JPEG used to be
accepted by some routes (magic matched *an* allowed type, not the
declared one), and a corrupt header-only file passed as READY evidence.
Every image upload therefore goes through three checks here:

1. magic bytes must match the *declared* content type;
2. Pillow must identify the file as that same format;
3. Pillow must fully decode it (``verify()`` then a fresh ``load()``),
   with a pixel-count cap so a small file cannot expand into a
   decompression bomb in memory.
"""
import io
import warnings

from PIL import Image

# 10 MB upload cap, but a highly compressible image can still declare
# enormous dimensions. 64 MP covers current phone cameras (<=48 MP)
# with headroom while bounding decode memory (~256 MB RGBA worst case,
# transiently, for a single upload).
MAX_IMAGE_PIXELS = 64_000_000

_MAGIC = {
    "image/jpeg": lambda c: c[:3] == b"\xff\xd8\xff",
    "image/png": lambda c: c[:8] == b"\x89PNG\r\n\x1a\n",
    "image/webp": lambda c: c[:4] == b"RIFF" and c[8:12] == b"WEBP",
}
_PIL_FORMAT = {"image/jpeg": "JPEG", "image/png": "PNG",
               "image/webp": "WEBP"}

IMAGE_TYPES = tuple(_MAGIC)


class InvalidImageError(ValueError):
    """Raised with a client-safe reason when image bytes are rejected."""


def validate_image_bytes(content: bytes, declared_type: str) -> None:
    """Raise InvalidImageError unless ``content`` is a decodable image
    of exactly ``declared_type``."""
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
