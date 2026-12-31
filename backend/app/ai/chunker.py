"""450-token chunks with 80-token overlap (blueprint p.3).

Word count is the token proxy (conservative for EN/HI/MR mixed
text); section headings (lines starting with '#') are carried as
section_ref so citations can point at a checklist section.
"""
import re

CHUNK_TOKENS = 450
OVERLAP_TOKENS = 80


def chunk_text(text: str, chunk_tokens=CHUNK_TOKENS,
               overlap=OVERLAP_TOKENS) -> list:
    """Return [{text, section_ref, token_count}, ...]."""
    words = (text or "").split()
    if not words:
        return []
    sections = _section_spans(text)
    chunks = []
    step = max(1, chunk_tokens - overlap)
    for start in range(0, len(words), step):
        piece = words[start:start + chunk_tokens]
        if not piece:
            break
        chunks.append({
            "text": " ".join(piece),
            "section_ref": _section_at(sections, start),
            "token_count": len(piece),
        })
        if start + chunk_tokens >= len(words):
            break
    return chunks


def _section_spans(text: str):
    spans, pos = [], 0
    for line in (text or "").splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            spans.append((pos, stripped.lstrip("# ").strip()[:255]))
        pos += len(line.split())
    return spans


def _section_at(spans, word_pos):
    current = None
    for pos, title in spans:
        if pos <= word_pos:
            current = title
        else:
            break
    return current


def sha256_text(text: str) -> str:
    import hashlib
    return hashlib.sha256((text or "").encode()).hexdigest()


_WS = re.compile(r"\s+")


def normalise(text: str) -> str:
    return _WS.sub(" ", text or "").strip()
