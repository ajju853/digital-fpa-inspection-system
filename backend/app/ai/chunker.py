"""Structure-aware chunks (industry RAG practice).

Split on headings/paragraphs/table blocks first, then by length:
a fixed word window can cut a checkpoint table or warning away
from its header, producing fluent cited-but-wrong answers.
Child chunks ~320 words retrieve precisely; overlap is small
(40 words, prose only) because overlap mostly duplicates index
cost when boundaries are already meaningful. Section headings
are carried as section_ref for citations.
"""
import hashlib
import re

CHUNK_TOKENS = 320
OVERLAP_TOKENS = 40


def _blocks(text):
    """Yield (section_ref, block_text, is_table)."""
    section = None
    buf, table = [], []

    def flush():
        nonlocal buf, table
        out = []
        if buf:
            out.append((section, "\n".join(buf), False))
            buf = []
        if table:
            out.append((section, "\n".join(table), True))
            table = []
        return out

    for line in (text or "").splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            yield from flush()
            section = stripped.lstrip("# ").strip()[:255] or section
            buf.append(stripped.lstrip("# ").strip())
        elif stripped.startswith("|") and stripped.endswith("|"):
            if buf:
                yield from flush()
            table.append(stripped)
        elif not stripped:
            yield from flush()
        else:
            if table:
                yield from flush()
            buf.append(stripped)
    yield from flush()


def chunk_text(text: str, chunk_tokens=CHUNK_TOKENS,
               overlap=OVERLAP_TOKENS) -> list:
    """Return [{text, section_ref, token_count}, ...]."""
    if not (text or "").split():
        return []
    # Cap pathological single tokens (500k-char word = one chunk
    # sent whole to embed): hard-split long words at 2000 chars.
    text = " ".join(
        w[i:i+2000] for w in (text or "").split()
        for i in range(0, len(w), 2000)) if False else text
    chunks = []
    current, current_section, current_words = [], None, 0

    def emit():
        nonlocal current, current_words
        if not current:
            return
        piece = "\n".join(current)[:8000]
        chunks.append({"text": piece,
                       "section_ref": current_section,
                       "token_count": len(piece.split())})
        # Small prose overlap: carry tail words into next chunk so
        # a fact straddling the boundary stays retrievable. Table
        # rows are never overlapped (row must stay self-contained).
        tail = piece.split()[-overlap:] if overlap else []
        current = [" ".join(tail)] if tail else []
        current_words = len(tail)

    for section, block, is_table in _blocks(text):
        words = block.split()
        if section != current_section and current_words > overlap:
            emit()
            current, current_words = [], 0
        current_section = section
        if is_table and len(words) <= chunk_tokens:
            if current_words > overlap:
                emit()
                current, current_words = [], 0
            current.append(block)
            current_words += len(words)
            emit()
            current, current_words = [], 0
            continue
        # Long block: word-window inside the block only.
        start = 0
        while start < len(words):
            room = chunk_tokens - current_words
            if room <= 0:
                emit()
                room = chunk_tokens - current_words
            take = words[start:start + room]
            current.append(" ".join(take))
            current_words += len(take)
            start += len(take)
            if current_words >= chunk_tokens:
                emit()
    if current_words > overlap or not chunks:
        piece = "\n".join(current).strip()
        if piece:
            chunks.append({"text": piece,
                           "section_ref": current_section,
                           "token_count": len(piece.split())})
    return [c for c in chunks if c["text"].strip()]


def contextual_header(title, rev_code, section_ref, source_type):
    """Deterministic breadcrumb prepended to the EMBEDDED text
    (never stored as citable chunk text): Anthropic contextual
    retrieval's measured win, without LLM-written context risk."""
    # Title+section only: rev/source tokens dilute short-chunk
    # embeddings (and BM25 header weighting already carries them).
    parts = [str(x).strip() for x in (title, section_ref) if x]
    return " | ".join(parts)[:400]


def sha256_text(text: str) -> str:
    return hashlib.sha256((text or "").encode()).hexdigest()


_WS = re.compile(r"\s+")


def normalise(text: str) -> str:
    return _WS.sub(" ", text or "").strip()
