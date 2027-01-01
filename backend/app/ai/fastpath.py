"""Deterministic instant answers — no LLM, no embedding (<1 s).

Why: on a CPU laptop a grounded LLM answer takes 15-33 s of
generation, but a large share of shop-floor questions are not
synthesis at all — they are record lookups ("give me all inspection
details", "gauge UAT-G-002 status?", "hi"). Industry copilots route
those to deterministic data paths and reserve the LLM for
how/why/compare. This module is that router:

* greeting            -> canned steer to a real question
* inspection list     -> role-scoped SQL counts + latest rows
* record lookup       -> extractive answer composed ONLY from the
                         retrieved chunk text (already RBAC-filtered
                         and PII-redacted at index time), with the
                         same [SRC-n] citations the LLM path uses

Safety contract is unchanged: copilot-only, draft-only, no verdicts,
no invented numbers (SQL counts / verbatim evidence only), inspector
sees own inspections only, store receiver gets no inspection data.
Anything ambiguous returns None and the normal RAG+LLM path runs.
"""
import re

from sqlalchemy import func

from .. import models
from .retriever import user_role_codes

_GREETING = re.compile(
    r"^(hi+|hello+|hey+|namaste|namaskar|good\s+(morning|afternoon|"
    r"evening)|नमस्ते|नमस्कार|हाय|हेलो)"
    r"(\s+(sir|madam|ji|bhai|team))?[\s!.?]*$", re.I)

# "give me all inspection details" / "inspection list dikhao" /
# "kitni inspections hain" — list/count intent, no specific record id.
_INSPECTION_WORD = re.compile(
    r"\b(inspections?|fpa)\b|निरीक्षण|इन्स्पेक्शन", re.I)
_LIST_INTENT = re.compile(
    r"\b(all|list|details?|show|give|kitn\w*|kiti|kitī|count|"
    r"how many|latest|recent|summary|status|dikhao|batao|saari|"
    r"sab|total)\b|"
    r"सभी|सूची|विवरण|कितने|कितनी|किती|दाखवा|सर्व|दिखाओ|दाखव",
    re.I)
# A specific record code (FPA-2026-0001, NCR-2026-0003, UAT-G-002,
# DEMO-PN-9999, GRN-...): lookup, not list.
_RECORD_CODE = re.compile(
    r"\b[A-Za-z]{2,}(?:-[A-Za-z0-9]+){1,4}\b")
_LOOKUP_INTENT = re.compile(
    r"\b(status|details?|about|what|which|when|due|calibration|"
    r"happened|show|give|check|kya|kab|batao|dikhao)\b|"
    r"क्या|कब|स्थिति|काय|केव्हा|कधी|स्थिती|कैलिब्रेशन|कॅलिब्रेशन", re.I)
# Synthesis questions must keep the LLM (extractive would mislead).
_SYNTHESIS = re.compile(
    r"\b(why|how\s+(to|do|should|can)|compare|difference|trend|"
    r"root cause|should|recommend|analyse|analyze|explain|steps?|"
    r"procedure|kyun|kaise|karan|kāraṇ|kaaran|"
    r"क्यों|कैसे|कारण)\b",
    re.I)


def classify(message):
    """'greeting' | 'inspection_list' | 'record_lookup' | None."""
    text = " ".join(str(message or "").split())
    if not text:
        return None
    if _GREETING.match(text):
        return "greeting"
    codes = record_codes(text)
    # Machine/checkpoint codes (MLD-06, CP-04) are filters, not
    # record identity; hyphenated prose (follow-up) is not a code.
    record = [c for c in codes if not re.match(
        r"(?i)^(MLD|ASM|FWL|CP)-\d+$", c)
        and not re.search(r"(?i)-PN-", c)]
    if _INSPECTION_WORD.search(text) and _LIST_INTENT.search(text) \
            and not record and not _SYNTHESIS.search(text):
        return "inspection_list"
    if record and _LOOKUP_INTENT.search(text) \
            and not _SYNTHESIS.search(text):
        return "record_lookup"
    return None


_GREETING_ANSWER = {
    "hi": "नमस्ते! मैं approved SOP और records से जवाब देता हूँ — "
          "जैसे gauge calibration, NCR या inspection details पूछिए।",
    "mr": "नमस्कार! मी मंजूर SOP आणि records वरून उत्तर देतो — "
          "उदा. gauge calibration, NCR किंवा inspection details विचारा.",
    "en": "Hi! I answer from approved SOPs and records — try a "
          "gauge calibration, an NCR number, or inspection details.",
    "hinglish": "Namaste! Main approved SOP aur records se jawab "
                "deta hoon — jaise gauge calibration, NCR ya "
                "inspection details poochhiye.",
}


def greeting_answer(language):
    return _GREETING_ANSWER.get(language or "en",
                                _GREETING_ANSWER["en"])


_MACHINE_CODE = re.compile(r"\b(MLD|ASM|FWL)-\d+\b", re.I)


def inspection_list_answer(db, user, language=None, limit=8,
                           message=None, machine_id=None,
                           part_id=None, machine_code=None,
                           part_number=None):
    """Role-scoped SQL summary; out-of-scope roles get an instant
    honest refusal dict (refused=True), never an LLM fall-through."""
    roles = set(user_role_codes(user))
    if not roles & {"INSPECTOR", "QUALITY_ENGINEER",
                    "QUALITY_MANAGER", "ADMINISTRATOR"}:
        # Store receiver: inspections are outside their role scope.
        # Instant honest refusal — never fall through to a slow LLM
        # call that answers with unrelated GRN policy text.
        text = {
            "hi": "Inspection details आपके role scope में नहीं हैं। "
                  "आप GRN / material records के बारे में पूछ सकते हैं।",
            "mr": "Inspection details तुमच्या role scope मध्ये नाहीत. "
                  "तुम्ही GRN / material records बद्दल विचारू शकता.",
            "hinglish": "Inspection details aapke role scope mein "
                        "nahi hain. Aap GRN / material records ke "
                        "baare mein poochh sakte hain.",
        }.get(language or "en",
              "Inspection details are outside your role scope. "
              "You can ask about GRN / material records instead.")
        return {"answer": text, "citations": [], "refused": True}
    insp = models.Inspection
    query = db.query(insp).filter(insp.inspection_kind == "FPA")
    # Machine/part filter from locked context or the message text
    # ("MLD-06 inspections list", "DEMO-PN-0001 kitni inspections")
    # must actually scope the SQL — previously the filter was
    # silently ignored and plant-wide counts answered a
    # machine-specific question. An unresolvable explicit filter
    # returns None so the caller falls through to RAG/refusal
    # instead of answering the wrong scope.
    from sqlalchemy import func as _func
    msg = str(message or "")
    codes_in_msg = record_codes(msg)
    machine_codes = [m.group(0).upper()
                     for m in _MACHINE_CODE.finditer(msg)]
    if machine_code:
        machine_codes.append(str(machine_code).strip().upper())
    if machine_id is not None:
        query = query.filter(insp.machine_id == machine_id)
    elif machine_codes:
        machine = (db.query(models.Machine)
                   .filter(_func.upper(models.Machine.code)
                           == machine_codes[0],
                           models.Machine.deleted_at.is_(None))
                   .first())
        if machine is None:
            return None
        query = query.filter(insp.machine_id == machine.id)
    part_numbers = [c for c in codes_in_msg
                    if re.search(r"(?i)-PN-", c)]
    if part_number:
        part_numbers.append(str(part_number).strip())
    if part_id is not None:
        query = query.filter(insp.part_revision_id.in_(
            db.query(models.PartRevision.id).filter(
                models.PartRevision.part_id == part_id)))
    elif part_numbers:
        part = (db.query(models.Part)
                .filter(_func.upper(models.Part.part_number)
                        == part_numbers[0].upper(),
                        models.Part.deleted_at.is_(None)).first())
        if part is None:
            return None
        query = query.filter(insp.part_revision_id.in_(
            db.query(models.PartRevision.id).filter(
                models.PartRevision.part_id == part.id)))
    own_only = "INSPECTOR" in roles and not roles & {
        "QUALITY_ENGINEER", "QUALITY_MANAGER", "ADMINISTRATOR"}
    if own_only:
        query = query.filter(insp.inspector_id == user.id)
    counts = dict(query.with_entities(insp.status, func.count(insp.id))
                  .group_by(insp.status).all())
    total = sum(counts.values())
    rows = (query.join(models.Machine,
                       insp.machine_id == models.Machine.id)
            .join(models.PartRevision,
                  insp.part_revision_id == models.PartRevision.id)
            .join(models.Part,
                  models.PartRevision.part_id == models.Part.id)
            .with_entities(
                insp.inspection_number, insp.status,
                models.Machine.code, models.Part.part_number,
                models.PartRevision.revision_code, insp.batch_lot,
                insp.submitted_at, insp.created_at, insp.id)
            .order_by(insp.created_at.desc(), insp.id.desc())
            .limit(limit).all())
    if total == 0:
        empty = {"hi": "अभी कोई inspection record नहीं है।",
                 "mr": "अजून कोणताही inspection record नाही.",
                 "hinglish": "Abhi koi inspection record nahi "
                             "hai."}.get(
                     language or "en", "No inspection records yet.")
        return {"answer": empty, "citations": [], "refused": False}
    scope = ("your" if own_only else "all")
    head = {"hi": f"कुल {total} inspections",
            "mr": f"एकूण {total} inspections",
            "hinglish": f"Kul {total} inspections"}.get(
                language or "en", f"{total} {scope} inspection(s)")
    by_status = ", ".join(f"{k} {v}" for k, v in
                          sorted(counts.items(), key=lambda x: -x[1]))
    lines = [f"{head}: {by_status}.",
             {"hi": "नवीनतम:", "mr": "नवीनतम:",
              "hinglish": "Latest:"}.get(
                 language or "en", "Latest:")]
    citations = []
    for n, (number, status, machine, part, rev, batch,
            submitted, created, iid) in enumerate(rows, start=1):
        when = submitted or created
        day = when.strftime("%d %b %Y") if when else "-"
        rev_label = rev if str(rev or "").lower().startswith("rev") \
            else f"Rev {rev}"
        # Master-data strings are free text (part_number/revision
        # have no code pattern): none may forge a [SRC-n] tag,
        # smuggle a URL/HTML, or break the one-line row. Batch
        # alone was sanitised before; every field gets it now.
        def _safe(value):
            cleaned = re.sub(r"[<>\[\]]|https?://\S+|www\.\S+",
                             "", str(value or "-"))
            return " ".join(cleaned.split()) or "-"

        lines.append(
            f"• {_safe(display_inspection_number(number))} · "
            f"{_safe(status)} · "
            f"{_safe(machine)} · "
            f"{_safe(part)} {_safe(rev_label)} · "
            f"batch {_safe(batch)} · {day} "
            f"[SRC-{n}]")
        citations.append({
            "tag": f"SRC-{n}", "document_id": str(iid),
            "source_type": "INSPECTION",
            "title": "Inspection "
                     + _safe(display_inspection_number(number)),
            "rev_code": status, "section_ref": None,
            "internal_route": f"/inspections/{iid}",
            "score": 1.0})
    if total > len(rows):
        more = {
            "hi": f"(+{total - len(rows)} और — पूरी सूची के लिए "
                  "History/Inspections खोलें)",
            "mr": f"(+{total - len(rows)} आणखी — संपूर्ण यादीसाठी "
                  "History/Inspections उघडा)",
            "hinglish": f"(+{total - len(rows)} aur — poori list "
                        "ke liye History/Inspections kholein)",
        }.get(language or "en",
              f"(+{total - len(rows)} more — open History/"
              f"Inspections for the full register)")
        lines.append(more)
    return {"answer": "\n".join(lines), "citations": citations,
            "refused": False}


def display_inspection_number(number):
    """Unnumbered drafts must never show a raw UUID to operators."""
    return number or "DRAFT (unnumbered)"


def record_codes(message):
    """Explicit digit-bearing record codes in the question
    (FPA-2026-000001, UAT-G-002). Hyphenated prose is excluded."""
    codes = []
    for match in _RECORD_CODE.finditer(str(message or "")):
        code = match.group(0)
        if any(ch.isdigit() for ch in code) \
                and code.upper() not in [c.upper() for c in codes]:
            codes.append(code)
    return codes


def _code_pattern(code):
    return re.compile(r"(?<![A-Za-z0-9-])" + re.escape(code)
                      + r"(?![A-Za-z0-9-])", re.I)


def _item_identity_code(item, code):
    """Code in title/rev = this IS the record; body mention is not."""
    pattern = _code_pattern(code)
    doc = getattr(item, "document", None)
    return any(h and pattern.search(str(h)) for h in
               [getattr(doc, "title", None),
                getattr(doc, "rev_code", None)])


def _item_matches_code(item, code):
    pattern = _code_pattern(code)
    doc = getattr(item, "document", None)
    chunk = getattr(item, "chunk", None)
    haystacks = [getattr(doc, "title", None),
                 getattr(doc, "rev_code", None),
                 getattr(chunk, "text", None)]
    return any(h and pattern.search(str(h)) for h in haystacks)


def filter_exact_record_matches(retrieved, codes):
    """Only chunks that actually contain a requested record code.

    Live P0: asking FPA-2026-000001 (missing from the index after
    the redaction bug) returned unrelated GRN-2026-* chunks at
    score 0.6125. Similarity is not identity: for an explicit
    code, a chunk without that exact code is never evidence.
    Exact matches also rank first regardless of fused score."""
    if not codes:
        return list(retrieved or [])
    items = list(retrieved or [])
    identity = [i for i in items if any(
        _item_identity_code(i, c) for c in codes)]
    if identity:
        return identity
    # No identity doc: a body mention is not the record itself.
    # Only accept mention when chunk heading/first line names it
    # (gauge/SOP chunks titled generically) — else honest refusal.
    out = []
    for item in items:
        text = str(getattr(getattr(item, "chunk", None), "text", "") or "")
        first = text.strip().splitlines()[0] if text.strip() else ""
        if any(_code_pattern(c).search(first) for c in codes):
            out.append(item)
    return out


_EXTRACTIVE_HEADER = {
    "hi": "मंजूर record से विवरण:",
    "mr": "मंजूर record मधून तपशील:",
}
_FIELD_LABELS = {
    "hi": {"Status": "स्थिति", "Severity": "गंभीरता",
           "Machine": "मशीन", "Part": "पार्ट", "Batch": "बैच",
           "Lot": "लॉट", "Supplier": "Supplier", "Quantity": "मात्रा",
           "Date": "तारीख", "Checkpoint": "Checkpoint",
           "Result": "परिणाम", "Grade": "Grade", "Revision": "Revision",
           "Calibration": "कैलिब्रेशन", "Due": "Due तारीख",
           "Last calibration": "पिछला कैलिब्रेशन",
           "Title": "शीर्षक", "Description": "विवरण",
           "Root cause": "मूल कारण", "Action": "कार्रवाई"},
    "mr": {"Status": "स्थिती", "Severity": "गंभीरता",
           "Machine": "मशीन", "Part": "पार्ट", "Batch": "बॅच",
           "Lot": "लॉट", "Supplier": "Supplier", "Quantity": "प्रमाण",
           "Date": "तारीख", "Checkpoint": "Checkpoint",
           "Result": "निकाल", "Grade": "Grade", "Revision": "Revision",
           "Calibration": "कॅलिब्रेशन", "Due": "Due तारीख",
           "Last calibration": "मागील कॅलिब्रेशन",
           "Title": "शीर्षक", "Description": "तपशील",
           "Root cause": "मूळ कारण", "Action": "कृती"},
}


def _localize_field_label(line, language):
    """Translate a leading 'Key:' label for HI/MR; evidence values
    (codes, dates, statuses) stay verbatim from the approved chunk."""
    labels = _FIELD_LABELS.get(language or "")
    if not labels or ":" not in line:
        return line
    key, _, rest = line.partition(":")
    translated = labels.get(key.strip())
    return f"{translated}:{rest}" if translated else line



def missing_record_text(codes, language=None):
    """Localized honest missing-record line (HI/MR/Hinglish/EN)."""
    joined = ", ".join(codes)
    return {
        "hi": f"{joined} के लिए कोई वर्तमान स्वीकृत record नहीं मिला।",
        "mr": f"{joined} साठी कोणताही सध्याचा मंजूर record "
              "सापडला नाही.",
        "hinglish": f"{joined} ke liye koi current approved "
                    "record nahi mila.",
    }.get(language or "en",
          f"No current approved record found for {joined}.")


def extractive_answer(retrieved, max_chars=900, codes=None,
                      language=None):
    """Verbatim evidence answer for a record lookup.

    Composed only from retrieved chunk lines (index-time redacted,
    RBAC-prefiltered). Heading lines and the most relevant lines of
    the top chunk, then one line each from the next sources. Every
    factual line carries its [SRC-n]. Returns None when the top
    evidence is too weak to present without synthesis.
    """
    if codes:
        retrieved = filter_exact_record_matches(retrieved, codes)
        if not retrieved:
            return None
    if not retrieved or retrieved[0].score < 0.5:
        return None
    from .safety import strip_invalid_citations
    lines, used = [], 0
    header = _EXTRACTIVE_HEADER.get(language or "")
    for n, item in enumerate(retrieved[:3], start=1):
        raw = [ln.strip(" #") for ln in
               str(item.chunk.text or "").splitlines() if ln.strip()]
        picked = raw[:4] if n == 1 else raw[:1]
        for line in picked:
            line = " ".join(line.split())[:300]
            # Output safety: verbatim chunk text must not smuggle
            # javascript:/external links/HTML/forged citations.
            line, _ = strip_invalid_citations(line, 0)
            line = _localize_field_label(line, language)
            if not line or used + len(line) > max_chars:
                continue
            lines.append(f"{line} [SRC-{n}]")
            used += len(line)
    if not lines:
        return None
    if codes:
        missing = [c for c in codes if not any(
            _item_matches_code(i, c) for i in retrieved)]
        if missing:
            lines.append(missing_record_text(missing, language))
    return "\n".join(([header] if header else []) + lines)
