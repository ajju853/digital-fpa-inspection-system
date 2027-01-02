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
# Same honest refusal in the asker's language: a Hindi question must
# not get an English "no evidence" wall. Fixed server-side strings
# only; the language key is whitelisted/detected, never raw input.
REFUSAL_TEXTS = {
    "hi": ("मुझे इसके लिए कोई वर्तमान स्वीकृत SOP या रिकॉर्ड नहीं "
           "मिला — आपके रोल को उपलब्ध दस्तावेज़ों में इसका प्रमाण "
           "नहीं है। Templates देखें या Quality Manager को बताएँ — "
           "मैं अनुमान नहीं लगाऊँगा।"),
    "mr": ("मला यासाठी कोणताही सध्याचा मंजूर SOP किंवा रेकॉर्ड "
           "सापडला नाही — तुमच्या भूमिकेला उपलब्ध दस्तऐवजांमध्ये "
           "याचा पुरावा नाही. Templates पहा किंवा Quality Manager "
           "यांना कळवा — मी अंदाज लावणार नाही."),
    "hinglish": ("Mujhe iske liye koi current approved SOP ya record "
                 "nahi mila — aapke role ko available documents mein "
                 "iska evidence nahi hai. Templates dekhein ya "
                 "Quality Manager ko batayein — main guess nahi "
                 "karunga."),
}


def refusal_text(language=None) -> str:
    return REFUSAL_TEXTS.get(
        str(language or "").strip().lower(), REFUSAL_TEXT)
INSUFFICIENT = "INSUFFICIENT_EVIDENCE"

# {1,6}: an unbounded \d+ let model output like [SRC-999...5000
# digits] crash int() (Python's 4300-digit limit) into a 500.
_CITE_RE = re.compile(r"\[SRC-(\d{1,6})(?:[^\]]*)\]")
_URL_RE = re.compile(
    r"https?:\\?/?/?\S+|www\.\S+|(?<![\w/])//[\w.-]+(?:/\S*)?"
    r"|\b(?:javascript|data|vbscript|file|ftp):\S+", re.I)
# Markdown links/images: [text](target) / ![alt](target) — the target
# is dropped, the visible text kept. Internal [SRC-n] tags have no
# "(...)" suffix and are handled by _CITE_RE first.
_MD_LINK_RE = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
# Intranet addresses have no dot in the domain (qa@nexvitech,
# store@plant-server): requiring a dot leaked those verbatim.
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*")
# 10-15 actual digits (separators don't count): the old pattern
# matched 8-digit dates like 2026-12-31 as "phone numbers". Dotted
# (98765.43210) and parenthesised ((98765) 43210, (022) 4890 1234)
# forms are phone numbers too; dotted/hyphenated dates stay safe
# because they carry only 8 digits, below the 10-digit floor.
_PHONE_RE = re.compile(
    r"(?<![\d(])(?:\+\d{1,3}[\s.-]?)?"
    r"(?:\(\d{2,5}\)[\s.-]?\d(?:[\s.-]?\d){4,9}"
    r"|\d(?:[\s.-]?\d){9,14})(?!\d)")


# Manufacturing/QMS record IDs are NOT phone numbers: the digit
# groups in FPA-2026-000001 (2026+000001 = 10 digits) matched
# _PHONE_RE and every real inspection ID was indexed as
# "FPA-[redacted-phone]" (live P0, 2027-01-01). Known record-code
# prefixes with hyphenated segments (at least one digit-bearing)
# are protected verbatim; bare phone shapes still redact.
# Multi-segment only ({2,4}): a single-segment prefix shielded a
# bare phone ("PO-9876543210" survived redaction verbatim). Real
# record IDs are multi-segment (FPA-2026-000001, UAT-G-002);
# single-segment codes (MLD-06, CP-04) are not phone-shaped and
# need no protection.
_RECORD_ID_RE = re.compile(
    r"\b(?:FPA|NCR|SCAR|GRN|CO|QRN|CAPA|SOP|CAL|UAT|LOT|MAT|CC|DN|"
    r"BATCH|WO|PO|INV|DEMO|MLD|ASM|FWL|CP|PN|GAUGE)"
    r"(?:-[A-Za-z0-9]+){2,4}\b", re.I)


def redact(text: str) -> str:
    """Strip emails/phone-like strings before indexing (PII guard).

    Record IDs (FPA-2026-000001, NCR-2026-000012, UAT-G-002)
    survive intact via placeholder protection; real phones
    (9876543210, +91 98765 43210, (022) 4890 1234) still redact.
    """
    protected = []

    def _protect(match):
        token = match.group(0)
        if not any(ch.isdigit() for ch in token):
            return token
        protected.append(token)
        return f"\x00{len(protected) - 1}\x00"

    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text or "")
    # Bound regex cost on pathological digit runs (quadratic scan):
    # a >64-char digit/separator run is never a phone to preserve.
    text = re.sub(r"[\d][\d\s.()-]{64,}\d", "[redacted-phone]", text)
    text = _RECORD_ID_RE.sub(_protect, text)
    text = _EMAIL_RE.sub("[redacted-email]", text)
    text = _PHONE_RE.sub("[redacted-phone]", text)
    for i, token in enumerate(protected):
        text = text.replace(f"\x00{i}\x00", token)
    return text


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
_HINDI_NUMBER_WORDS = {
    "शून्य":0,"एक":1,"दो":2,"तीन":3,"चार":4,"पाँच":5,"पांच":5,"छह":6,
    "सात":7,"आठ":8,"नौ":9,"दस":10,"बीस":20,"तीस":30,"चालीस":40,
    "पचास":50,"साठ":60,"सत्तर":70,"अस्सी":80,"नब्बे":90,"सौ":100,
    "हजार":1000,"हज़ार":1000,"लाख":100000,"करोड़":10000000,
    "पन्नास":50,"शंभर":100,"हजार":1000}
_HINDI_NUMBER_RE = re.compile(
    "(" + "|".join(sorted(_HINDI_NUMBER_WORDS, key=len, reverse=True)) + ")")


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
    found = re.findall(r"(?<![\w.])\d[\d,]*(?:\.\d+)?(?!\d)(?!\.\d)", text)
    bad = set()
    for n in found:
        plain = n.replace(",", "")
        ok = plain.isascii() and len(plain) <= 18 and (
            int(plain) in allowed if "." not in plain
            else float(plain) in {float(a) for a in allowed})
        if not ok:
            bad.add(n)
    # hyphenated spelled numbers: ninety-nine = 99
    for m in re.finditer(r"(?i)\b(twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)-"
                         r"(one|two|three|four|five|six|seven|eight|nine)\b", text):
        val = _NUMBER_WORDS[m.group(1).lower()] + _NUMBER_WORDS[m.group(2).lower()]
        if val not in allowed:
            bad.add(m.group(0).lower())
    bad.update(m.group(1).lower() for m in _NUMBER_WORD_RE.finditer(text)
               if _NUMBER_WORDS[m.group(1).lower()] not in allowed)
    bad.update(m.group(1) for m in _HINDI_NUMBER_RE.finditer(text)
               if _HINDI_NUMBER_WORDS[m.group(1)] not in allowed)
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
        if n in _NUMBER_WORDS or "-" in n and n.replace("-","").isalpha():
            text = re.sub(rf"(?i)(?<![\w-]){re.escape(n)}(?![\w-])",
                          "[verify]", text)
        elif n in _HINDI_NUMBER_WORDS:
            text = text.replace(n, "[verify]")
        else:
            text = re.sub(rf"(?<![\w.]){re.escape(n)}(?!\d)(?!\.\d)",
                          "[verify]", text)
    # Any remaining spelled number whose value SQL supplied stays;
    # placeholders restore the exact citation tags.
    for i, tag in enumerate(tags):
        text = text.replace(chr(0xE000 + i), tag)
    return text


# ---- Grounded-number + verdict guard (CHAT / NCR / SCAR) ----------
# A citation alone must not launder an invented spec: "torque 999 Nm
# [SRC-1]" passed verify_answer before. Every number in the answer
# (digits, decimals, spelled-out) must appear in the retrieved chunk
# text / document title / rev_code, or in deterministic SQL stats.
# Invented numbers become [verify], mirroring the shift-brief guard.
# Citation tags are protected; dates/rev codes present in the chunks
# pass because their numeric parts are in the evidence set.
_EVIDENCE_NUMBER_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")
# (?!\d) not (?!\w): "999Nm" is still an invented spec, while a
# leading letter ("cavity2", "W2") is an identifier, not a number.
_ANSWER_NUMBER_RE = re.compile(
    r"(?<![\w.])\d[\d,]*(?:\.\d+)?(?!\d)(?!\.\d)")


def _number_value(raw: str):
    try:
        value = float(str(raw).replace(",", ""))
    except (TypeError, ValueError):
        return None
    return value


def allowed_numbers(evidence_texts=(), stats: dict | None = None) -> set:
    """Numeric values the answer may legitimately repeat."""
    allowed = set()
    for text in evidence_texts or ():
        for raw in _EVIDENCE_NUMBER_RE.findall(str(text or "")):
            value = _number_value(raw)
            if value is not None:
                allowed.add(value)
        # Spelled numbers in evidence ("fifty Nm") ground both the
        # word and its digit form in the answer.
        for match in _NUMBER_WORD_RE.finditer(str(text or "")):
            allowed.add(float(_NUMBER_WORDS[match.group(1).lower()]))
        for match in _HINDI_NUMBER_RE.finditer(str(text or "")):
            allowed.add(float(_HINDI_NUMBER_WORDS[match.group(1)]))
    for value in (stats or {}).values():
        if isinstance(value, (int, float)) \
                and not isinstance(value, bool):
            allowed.add(float(value))
    return allowed


def guard_grounded_numbers(answer: str, evidence_texts=(),
                           stats: dict | None = None) -> str:
    """Replace numbers absent from evidence/stats with [verify]."""
    allowed = allowed_numbers(evidence_texts, stats)
    tags = []

    def _stash(match):
        tags.append(match.group(0))
        return chr(0xE000 + len(tags) - 1)

    text = _CITE_RE.sub(_stash, re.sub(
        r"[\ue000-\ue0ff]", "", answer or ""))

    def _digit_repl(match):
        value = _number_value(match.group(0))
        return match.group(0) if value in allowed else "[verify]"

    text = _ANSWER_NUMBER_RE.sub(_digit_repl, text)

    def _word_repl(match):
        value = float(_NUMBER_WORDS[match.group(1).lower()])
        return match.group(0) if value in allowed else "[verify]"

    text = _NUMBER_WORD_RE.sub(_word_repl, text)
    # Hindi/Marathi spelled numbers are the same invented spec
    # ("पचास Nm") — numbers_outside_stats already guarded them
    # for shift briefs; the grounded guard must too.
    def _hindi_repl(match):
        value = float(_HINDI_NUMBER_WORDS[match.group(1)])
        return match.group(0) if value in allowed else "[verify]"

    text = _HINDI_NUMBER_RE.sub(_hindi_repl, text)
    for i, tag in enumerate(tags):
        text = text.replace(chr(0xE000 + i), tag)
    return text


# The copilot is draft-only: it must never issue the quality verdict.
# Procedural SOP wording ("if NG, reject the lot per SOP") is not an
# AI decision on *this* part and is left alone; demonstrative /
# first-person / labelled verdicts are stripped.
_VERDICT_RES = (
    re.compile(r"(?i)\b(?:i|we|the ai|ai|copilot)\s+"
               r"(?:approve|reject|pass|fail|accept)\b[^.\n]*"),
    re.compile(r"(?i)\b(?:approve|reject|pass|fail|accept)\s+"
               r"(?:this|the)\s+(?:part|inspection|lot|batch|piece|"
               r"component|material)\b"),
    re.compile(r"(?i)\b(?:this|the)\s+(?:part|inspection|lot|batch|"
               r"piece|component)\s+(?:is|was|has been|should be|"
               r"must be)?\s*(?:approved|rejected|passed|failed|"
               r"accepted|ok|ng)\b"),
    re.compile(r"(?i)\bmark\s+(?:it|this|the\s+part)\s+(?:as\s+)?"
               r"(?:approved|rejected|pass|passed|fail|failed|ok|ng)\b"),
    re.compile(r"(?i)\b(?:verdict|decision|result)\s*[:=]\s*"
               r"(?:approved?|rejected?|pass|fail|ok|ng)\b"),
    # Hinglish/Hindi verdicts: HI/MR/Hinglish answers are a
    # first-class path, so the copilot-only guard must cover
    # "yeh part approved hai" / "is lot ko reject kar do" too.
    # Narrow demonstrative/imperative shapes only — procedural
    # SOP wording ("NG ho to lot reject karo per SOP") without a
    # demonstrative subject is left alone, mirroring English.
    re.compile(r"(?i)\b(?:yeh|ye|is|iss|yah)\s+"
               r"(?:part|inspection|lot|batch|piece|component|"
               r"material)\s+(?:ko\s+)?"
               r"(?:approved?|rejected?|pass|fail|ok|ng)\b[^.\n]*"),
    re.compile(r"(?i)\b(?:is|iss|yeh|ye)\s+"
               r"(?:part|inspection|lot|batch|piece|component|"
               r"material)\s+ko\s+"
               r"(?:approve|reject|pass|fail|accept)\s+"
               r"(?:kar\s*do|karo|kar\s*dena|kijiye)\b"),
    re.compile(r"(?:यह|ये|इस)\s+"
               r"(?:पार्ट|लॉट|बैच|इन्स्पेक्शन|निरीक्षण)\s+"
               r"(?:approved?|rejected?|pass|fail|ok|ng|"
               r"स्वीकृत|अस्वीकृत)\b[^।\n]*", re.I),
    # Marathi verdicts: "हा पार्ट approved आहे" / "हा लॉट reject
    # करा" / "निर्णय: मंजूर" — same demonstrative/imperative/
    # labelled shapes as English/Hindi; procedural SOP wording
    # without a demonstrative subject stays.
    re.compile(r"(?:हा|हे|ही|या)\s+"
               r"(?:पार्ट|लॉट|बॅच|इन्स्पेक्शन|निरीक्षण|माल)\s+"
               r"(?:approved?|rejected?|pass|fail|ok|ng|मंजूर|"
               r"नाकारलेला|नाकारलेली|स्वीकृत|अस्वीकृत)\b[^।\n]*",
               re.I),
    re.compile(r"(?:हा|हे|ही|या)\s+"
               r"(?:पार्ट|लॉट|बॅच|इन्स्पेक्शन|निरीक्षण|माल)\s+"
               r"(?:approve|reject|pass|fail|accept|मंजूर|नाकारा?)\s+"
               r"(?:करा|करावे|करू नका)\b", re.I),
    re.compile(r"(?:निर्णय|निकाल)\s*[:=]\s*"
               r"(?:approved?|rejected?|pass|fail|ok|ng|मंजूर|"
               r"नाकारलेला|स्वीकृत|अस्वीकृत)\b", re.I),
)
VERDICT_PLACEHOLDER = "[human decision required]"


def strip_verdict_phrases(answer: str) -> str:
    text = answer or ""
    for pattern in _VERDICT_RES:
        text = pattern.sub(VERDICT_PLACEHOLDER, text)
    return text


def guard_answer(answer: str, evidence_texts=(),
                 stats: dict | None = None) -> str:
    """Verdict strip + grounded-number guard, in that order."""
    return guard_grounded_numbers(
        strip_verdict_phrases(answer), evidence_texts, stats)
