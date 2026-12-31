"""Output safety: citation validation, link stripping, refusal.

Every factual answer must cite server-verified [SRC-n] tags that map
to retrieved, RBAC-permitted, is_current documents. Invalid tags and
external URLs are stripped; an answer with no valid citation (or an
INSUFFICIENT_EVIDENCE marker) becomes an honest refusal.
"""
import re

REFUSAL_TEXT = (
    "I found no current approved SOP or record covering this in the "
    "documents your role can access. Check Templates or escalate to "
    "your Quality Manager — I will not guess.")
INSUFFICIENT = "INSUFFICIENT_EVIDENCE"

_CITE_RE = re.compile(r"\[SRC-(\d+)(?:[^\]]*)\]")
_URL_RE = re.compile(r"https?://\S+|www\.\S+", re.I)
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
_PHONE_RE = re.compile(r"(?<!\d)(?:\+?\d[\d\s-]{8,}\d)(?!\d)")


def redact(text: str) -> str:
    """Strip emails/phone-like strings before indexing (PII guard)."""
    text = _EMAIL_RE.sub("[redacted-email]", text or "")
    return _PHONE_RE.sub("[redacted-phone]", text)


def strip_invalid_citations(answer: str, valid_count: int):
    """Return (clean_answer, cited_indexes_1based)."""
    cited = []

    def _repl(match):
        n = int(match.group(1))
        if 1 <= n <= valid_count:
            if n not in cited:
                cited.append(n)
            return f"[SRC-{n}]"
        return ""  # fabricated / out-of-range citation: strip

    clean = _CITE_RE.sub(_repl, answer or "")
    clean = _URL_RE.sub("[external link removed]", clean)
    # OWASP LLM05: model output is untrusted — no raw HTML/script
    # ever reaches web/mobile renderers.
    clean = re.sub(r"<[^>]+>", "", clean)
    clean = re.sub(r"[ \t]{2,}", " ", clean).strip()
    return clean, cited


def verify_answer(answer: str, valid_count: int):
    """(text, cited_indexes, refused). Refuses rather than guessing."""
    if not answer or INSUFFICIENT in answer:
        return REFUSAL_TEXT, [], True
    clean, cited = strip_invalid_citations(answer, valid_count)
    if not cited:
        return REFUSAL_TEXT, [], True
    return clean, cited, False


def numbers_outside_stats(answer: str, stats: dict) -> list:
    """Integers in prose that SQL did not supply (LLM-maths guard)."""
    allowed = {str(int(v)) for v in (stats or {}).values()
               if isinstance(v, (int, float))}
    found = re.findall(r"(?<!\w)\d+(?!\w)", answer or "")
    return sorted({n for n in found if n not in allowed})


def replace_numbers_outside_stats(answer: str, stats: dict) -> str:
    """Replace invented integers with [verify], word-boundary only.

    A plain str.replace would corrupt allowed numbers that merely
    contain an invented one as a substring (invented "2" turning an
    allowed "12"/"20" into "1[verify]"/"[verify]0") and identifiers
    like "cavity2". The (?<!\\w)/(?!\\w) anchors mirror the detector
    in numbers_outside_stats, so only standalone integers change.
    """
    text = answer or ""
    for n in numbers_outside_stats(text, stats):
        text = re.sub(rf"(?<!\w){re.escape(n)}(?!\w)", "[verify]", text)
    return text
