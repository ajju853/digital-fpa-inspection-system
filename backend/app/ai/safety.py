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

# {1,6}: an unbounded \d+ let model output like [SRC-999...5000
# digits] crash int() (Python's 4300-digit limit) into a 500.
_CITE_RE = re.compile(r"\[SRC-(\d{1,6})(?:[^\]]*)\]")
_URL_RE = re.compile(
    r"https?://\S+|www\.\S+|(?<![\w/])//[\w.-]+\.[a-z]{2,}(?:/\S*)?"
    r"|\b(?:javascript|data|vbscript|file):\S+", re.I)
# Markdown links/images: [text](target) / ![alt](target) — the target
# is dropped, the visible text kept. Internal [SRC-n] tags have no
# "(...)" suffix and are handled by _CITE_RE first.
_MD_LINK_RE = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
# 10-15 actual digits (separators don't count): the old pattern
# matched 8-digit dates like 2026-12-31 as "phone numbers".
_PHONE_RE = re.compile(
    r"(?<!\d)(?:\+\d{1,3}[\s-]?)?\d(?:[\s-]?\d){9,14}(?!\d)")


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
    clean = _MD_LINK_RE.sub(r"\1", clean)
    clean = _URL_RE.sub("[external link removed]", clean)
    # Model output must not echo PII even if the question/context
    # carried it (index-time redaction alone is not enough).
    clean = redact(clean)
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


_NUMBER_WORDS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
    "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40,
    "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80,
    "ninety": 90, "hundred": 100, "thousand": 1000,
    "lakh": 100000, "million": 1000000, "crore": 10000000,
    "billion": 1000000000, "dozen": 12,
}
_NUMBER_WORD_RE = re.compile(
    r"(?i)(?<![\w-])(" + "|".join(sorted(_NUMBER_WORDS, key=len,
                                         reverse=True)) + r")(?![\w-])")


def _allowed_numbers(stats: dict) -> set:
    return {int(v) for v in (stats or {}).values()
            if isinstance(v, (int, float)) and not isinstance(v, bool)}


def numbers_outside_stats(answer: str, stats: dict) -> list:
    """Integers in prose that SQL did not supply (LLM-maths guard).

    Spelled-out numbers count too: "fifty inspections" is the same
    invented count as "50 inspections". Citation tags [SRC-n] are
    server-verified references, not counts, and are ignored."""
    allowed = _allowed_numbers(stats)
    text = _CITE_RE.sub("", answer or "")
    found = re.findall(r"(?<!\w)\d+(?!\w)", text)
    bad = {n for n in found
           if not (n.isascii() and len(n) <= 18
                   and int(n) in allowed)}
    bad.update(m.group(1).lower() for m in _NUMBER_WORD_RE.finditer(text)
               if _NUMBER_WORDS[m.group(1).lower()] not in allowed)
    return sorted(bad)


def replace_numbers_outside_stats(answer: str, stats: dict) -> str:
    """Replace invented numbers with [verify], word-boundary only.

    A plain str.replace would corrupt allowed numbers that merely
    contain an invented one as a substring (invented "2" turning an
    allowed "12"/"20" into "1[verify]"/"[verify]0") and identifiers
    like "cavity2". The (?<!\\w)/(?!\\w) anchors mirror the detector
    in numbers_outside_stats, so only standalone numbers change.
    [SRC-n] citation tags are protected, never rewritten.
    """
    allowed = _allowed_numbers(stats)
    tags = []

    def _stash(match):
        tags.append(match.group(0))
        # Private-use placeholder with no digits/letters, so the
        # number replacement below cannot rewrite the placeholder.
        return chr(0xE000 + len(tags) - 1)

    text = _CITE_RE.sub(_stash, re.sub(
        r"[\ue000-\ue0ff]", "", answer or ""))
    for n in numbers_outside_stats(text, stats):
        if n in _NUMBER_WORDS:
            text = re.sub(rf"(?i)(?<![\w-]){re.escape(n)}(?![\w-])",
                          "[verify]", text)
        else:
            text = re.sub(rf"(?<!\w){re.escape(n)}(?!\w)",
                          "[verify]", text)
    # Any remaining spelled number whose value SQL supplied stays;
    # placeholders restore the exact citation tags.
    for i, tag in enumerate(tags):
        text = text.replace(chr(0xE000 + i), tag)
    return text
