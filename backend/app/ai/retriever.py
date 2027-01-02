"""Hybrid retrieval: hard SQL RBAC prefilter, then BM25 + vector RRF.

Order matters (blueprint p.3): is_current + role_scope + owner +
machine/part filters run in SQL BEFORE any scoring, so unpermitted
chunks never enter the LLM context — this is never left to prompt
instructions. BM25 (FTS-style, pure Python over the prefiltered
candidate set; swappable for SQLite FTS5/pgvector) and cosine
vector similarity are fused with Reciprocal Rank Fusion (k=60),
top-20 fused -> keep top-6. The min-score gate uses the best
chunk's relevance; below AI_MIN_SCORE the router refuses without
calling the LLM.
"""
import math
import re
import threading
from array import array
from collections import Counter, OrderedDict
from functools import lru_cache
from dataclasses import dataclass
from types import SimpleNamespace

from sqlalchemy import and_, or_

from .cross_lingual import expand_query
from .models import ALL_ROLES, AiChunk, AiDocument
from .ollama_client import tokenize

RRF_K = 60
CANDIDATE_CAP = 2000
KEEP_TOP = 6
FUSE_TOP = 20

# Derived per-chunk cache: token counter + L2-normalised vector.
# Load-test fix: the old key sha256'd the chunk text AND
# repr(embedding) for every candidate on every query, so a cache
# "hit" cost as much as a cold derivation at 1024-d (hit 858ms ~
# cold 829ms / 2000 candidates). The key is now O(1) fields only.
# Correctness under mutation: reindex deletes/recreates chunk rows
# (new ids), but vector_store.upsert/delete DO mutate
# embedding/embed_model in place under the same id — those writes
# go through the ORM, so TimestampMixin.updated_at (onupdate)
# changes, and updated_at is in the key. embed_model/token_count
# plus the header fields (title/rev/section/source_type, which
# feed BM25 tokens) stay in the key as cheap strings. A bulk SQL
# UPDATE that bypasses the ORM onupdate would not be seen; no such
# path exists for ai_chunks (checked outbox_worker/vector_store).
# Bounded: 2048 chunks; unit vectors are array('f') (4 bytes/dim,
# ~4KB @1024-d vs ~35.6KB for a tuple of Python floats), so the
# vector payload at cap is ~8MB, not ~146MB.
_DERIVED_MAX = 2048
_derived = OrderedDict()
_derived_lock = threading.Lock()


def _derived_for(chunk, doc):
    key = (str(chunk.id), chunk.embed_model, chunk.token_count,
           getattr(chunk, "updated_at", None),
           doc.title, doc.rev_code, chunk.section_ref,
           doc.source_type)
    with _derived_lock:
        hit = _derived.get(key)
        if hit is not None:
            _derived.move_to_end(key)
            return hit
    # Contextual header (title/rev/section) repeated for BM25 field
    # weighting: exact gauge/part/NCR codes live in titles, and a
    # chunk whose body never repeats its own ID must still match it.
    header = " ".join(str(x or "") for x in (
        doc.title, doc.rev_code, chunk.section_ref, doc.source_type))
    tokens = tokenize(chunk.text)
    if len(tokens) >= 60:
        tokens = tokenize(header) + tokens
    vec = chunk.embedding or []
    norm = math.sqrt(sum(float(x) * float(x) for x in vec
                         if isinstance(x, (int, float))
                         and not isinstance(x, bool)
                         and math.isfinite(x))) or 1.0
    # array('f'): float32 storage. Cosine below is a dot product of
    # unit vectors; float32 rounding (~1e-7 relative) cannot move a
    # score across the min-score gate in any material way, and the
    # exact-code boosts are applied separately.
    unit = array("f", ((float(x) / norm)
                       if isinstance(x, (int, float))
                       and not isinstance(x, bool)
                       and math.isfinite(x) else 0.0 for x in vec))
    value = (Counter(tokens), len(tokens), unit)
    with _derived_lock:
        _derived[key] = value
        _derived.move_to_end(key)
        while len(_derived) > _DERIVED_MAX:
            _derived.popitem(last=False)
    return value


def pack_context(retrieved, max_chars=9000, max_chunks=5):
    """Fewer, better chunks for a small CPU model.

    Drops weak tail chunks (score far below best), caps total
    context chars, and orders best first / second-best last
    (lost-in-the-middle mitigation). Citation numbering follows
    this order, so callers must use the returned list everywhere.
    At least the best chunk is always kept.
    """
    if not retrieved:
        return []
    best = retrieved[0].score
    floor = max(0.0, best * 0.55)
    kept, total = [], 0
    for i, item in enumerate(retrieved):
        if len(kept) >= max_chunks:
            break
        if i >= 2 and item.score < floor:
            continue
        size = len(item.chunk.text or "")
        if not kept and size > max_chars:
            # First chunk must not blow the context cap whole.
            from copy import copy as _copy
            item = _copy(item); item.chunk = _copy(item.chunk)
            item.chunk.text = item.chunk.text[:max_chars]
            size = max_chars
        if kept and total + size > max_chars:
            continue
        kept.append(item)
        total += size
    if len(kept) > 2:
        kept = [kept[0]] + kept[2:] + [kept[1]]
    return kept


@dataclass
class Retrieved:
    document: AiDocument
    chunk: AiChunk
    score: float          # relevance for the min-score gate
    rrf: float
    bm25: float
    cosine: float


def user_role_codes(user) -> list:
    return [r.code for r in getattr(user, "roles", []) or []]


def primary_role(user) -> str:
    roles = user_role_codes(user)
    for preferred in ("QUALITY_MANAGER", "QUALITY_ENGINEER",
                      "ADMINISTRATOR", "INSPECTOR", "STORE_RECEIVER"):
        if preferred in roles:
            return preferred
    # Fail closed and honest in the audit log: a role-less or
    # unknown-role caller is not silently relabelled INSPECTOR.
    return roles[0][:32] if roles else "NONE"


def prefilter_query(db, user, machine_id=None, part_id=None,
                    source_types=None):
    """SQL-only candidate set for this user. No scoring happens here."""
    # Only the five blueprint roles exist in role_scope. Unknown /
    # custom / missing roles fail closed (empty candidate set) rather
    # than defaulting to INSPECTOR, and LIKE wildcards in a role code
    # (%, _) can never widen the match: codes are allowlisted first,
    # then escaped anyway.
    roles = [r for r in user_role_codes(user) if r in ALL_ROLES]
    if not roles:
        return (db.query(AiChunk, AiDocument)
                .join(AiDocument, AiChunk.document_id == AiDocument.id)
                .filter(False))
    role_clause = or_(*[
        AiDocument.role_scope.like(
            "%,"
            + role.replace("\\", "\\\\").replace("%", "\\%")
                  .replace("_", "\\_")
            + ",%", escape="\\") for role in roles])
    # Inspector: own inspections only. QE/QM/Admin see all inspections
    # (their role_scope already excludes store). Enforced in SQL.
    if "INSPECTOR" in roles and not (
            {"QUALITY_ENGINEER", "QUALITY_MANAGER", "ADMINISTRATOR"}
            & set(roles)):
        owner_clause = or_(
            AiDocument.source_type.notin_(("INSPECTION", "SKILL_CERT")),
            AiDocument.owner_id == user.id)
    else:
        owner_clause = True
    query = (db.query(AiChunk, AiDocument)
             .join(AiDocument, AiChunk.document_id == AiDocument.id)
             .filter(AiDocument.is_current.is_(True))
             .filter(role_clause)
             .filter(owner_clause))
    if source_types:
        query = query.filter(AiDocument.source_type.in_(source_types))
    if machine_id is not None:
        query = query.filter(or_(AiDocument.machine_id.is_(None),
                                 AiDocument.machine_id == machine_id))
    if part_id is not None:
        query = query.filter(or_(AiDocument.part_id.is_(None),
                                 AiDocument.part_id == part_id))
    return query


def _bm25_scores(query_tokens, docs_tokens):
    """Okapi BM25 (k1=1.5, b=0.75) over the prefiltered candidates.
    docs_tokens entries may be token lists or (Counter, length)."""
    n = len(docs_tokens)
    if n == 0 or not query_tokens:
        return [0.0] * n
    norm_docs = []
    for entry in docs_tokens:
        if isinstance(entry, tuple):
            norm_docs.append(entry)
        else:
            norm_docs.append((Counter(entry), len(entry)))
    avg_len = sum(length for _, length in norm_docs) / n or 1.0
    df = Counter()
    for tf, _ in norm_docs:
        df.update(tf.keys())
    scores = []
    for tf, length0 in norm_docs:
        length = length0 or 1
        score = 0.0
        for term in set(query_tokens):
            if term not in tf:
                continue
            idf = math.log(1 + (n - df[term] + 0.5) / (df[term] + 0.5))
            freq = tf[term]
            score += idf * (freq * 2.5) / (
                freq + 1.5 * (0.25 + 0.75 * length / avg_len))
        scores.append(score)
    return scores


def _cosine(a, b):
    if not a or not b or len(a) != len(b):
        return 0.0
    try:
        if not all(isinstance(x, (int, float))
                   and not isinstance(x, bool) and math.isfinite(x)
                   for x in list(a) + list(b)):
            return 0.0  # NaN/inf stored vector: no relevance, ever
        dot = sum(x * y for x, y in zip(a, b))
        na = math.sqrt(sum(x * x for x in a)) or 1.0
        nb = math.sqrt(sum(y * y for y in b)) or 1.0
        value = dot / (na * nb)
    except (TypeError, ValueError, OverflowError):
        return 0.0
    return value if math.isfinite(value) else 0.0


# Stopwords never count toward BM25 term coverage: a chunk matching
# only "what/is/the" plus one rare domain word has not matched the
# question. EN + Hinglish + Devanagari question words (expansion
# terms are domain words and always count).
_STOPWORDS = frozenset({
    "the", "a", "an", "is", "are", "was", "were", "what", "how",
    "when", "where", "why", "which", "who", "for", "of", "to", "in",
    "on", "at", "and", "or", "do", "does", "did", "should", "can",
    "could", "please", "tell", "me", "kya", "kaise", "kab", "hai",
    "hain", "ka", "ki", "ke", "mein", "par", "se", "batao",
    "क्या", "कैसे", "कब", "है", "हैं", "का", "की", "के", "में", "पर",
    "से", "काय", "कसे", "आहे", "चा", "ची", "चे",
})
# Cap for a BM25 score earned by a single matched content term of a
# multi-term query: one rare word's IDF alone must not clear the
# relevance gate (default AI_MIN_SCORE 0.35).
_SINGLE_TERM_BM25_CAP = 0.2


@lru_cache(maxsize=128)
def _code_pattern(code):
    """Compiled once per code (load-test fix: _code_in used to
    recompile the regex for every candidate row)."""
    return re.compile(
        r"(?<![A-Za-z0-9-])" + re.escape(code)
        + r"(?![A-Za-z0-9-])", re.I)


def _code_in(code, *haystacks):
    pattern = _code_pattern(code)
    return any(h and pattern.search(str(h)) for h in haystacks)


def retrieve(db, user, query_text, client, machine_id=None,
             part_id=None, source_types=None, keep=KEEP_TOP,
             exclude_source_ids=None, min_score=None):
    """Return (top Retrieved list, best_relevance_score).

    Raises AiUnavailable (via client.embed) when Ollama is down so
    the router can answer an honest 503 instead of guessing.
    Sub-threshold chunks are dropped from the returned context (a
    weak doc must not become citable just because a strong doc
    cleared the gate); best_relevance still reports the best score
    seen so the router's refusal gate judges the same evidence.
    """
    if min_score is None:
        from ..config import get_settings
        min_score = get_settings().ai_min_score
    # Cross-lingual expansion (HI/Hinglish/MR domain terms -> the
    # English SOP vocabulary): retrieval-only, the prompt/audit keep
    # the original wording. Without it a Devanagari question has
    # zero lexical overlap with English chunks (BM25=0) and the
    # min-score gate refuses answerable questions. RBAC prefilter
    # above is untouched; the gate threshold is not lowered.
    expanded_query = expand_query(query_text)
    # Embed first so an Ollama outage still surfaces as
    # AiUnavailable (503), not a silent refusal.
    query_vec = client.embed([expanded_query])[0]
    query = prefilter_query(db, user, machine_id, part_id,
                            source_types)
    # Exclusions and the embed-model filter run in SQL BEFORE the
    # candidate cap: filtering after LIMIT let excluded/foreign-
    # model rows eat cap slots and starve permitted candidates.
    # Vectors from a different embed model live in a different
    # space: comparing them to this model's query vector fabricates
    # relevance. Only chunks embedded by the active model score;
    # after a model change an admin reindex repopulates them.
    if exclude_source_ids:
        query = query.filter(AiDocument.source_id.notin_(
            [str(s) for s in exclude_source_ids]))
    embed_model = getattr(client, "embed_model", None)
    if embed_model:
        query = query.filter(AiChunk.embed_model == embed_model)
    # Deterministic candidate order before the cap (newest documents
    # first, stable id/chunk tiebreaks): an unordered LIMIT 2000
    # returned an arbitrary, run-varying subset once the corpus
    # outgrew the cap.
    # Column projection, not ORM entities: loading 2000 full
    # AiChunk/AiDocument objects (identity map, relationships)
    # per question dominated retrieval on CPU. Plain namespaces
    # carry exactly the fields scoring/citations use.
    projected = query.with_entities(
        AiChunk.id, AiChunk.document_id, AiChunk.chunk_idx,
        AiChunk.text, AiChunk.section_ref, AiChunk.token_count,
        AiChunk.embed_model, AiChunk.embedding, AiChunk.updated_at,
        AiDocument.id, AiDocument.source_type, AiDocument.source_id,
        AiDocument.title, AiDocument.rev_code,
        AiDocument.internal_route, AiDocument.machine_id,
        AiDocument.part_id, AiDocument.owner_id)
    # Per-source-type caps: a single global newest-2000 cap let
    # thousands of inspection chunks starve older SOP/template/
    # gauge docs out of the candidate set entirely (silent
    # "no record"). Each type keeps its own newest slice.
    _types = [t for (t,) in query.with_entities(
        AiDocument.source_type).distinct().all()]
    _per_type = max(250, CANDIDATE_CAP // max(1, len(_types)))
    _raw = []
    for _t in _types:
        _raw.extend(projected.filter(AiDocument.source_type == _t)
                    .order_by(AiDocument.updated_at.desc(),
                              AiDocument.id, AiChunk.chunk_idx,
                              AiChunk.id).limit(_per_type).all())
    # Exact record-code rows are always candidates, any age.
    _codes0 = [m.group(0) for m in re.finditer(
        r"\b[A-Za-z]{2,}(?:-[A-Za-z0-9]+){1,4}\b",
        str(query_text or ""))
        if any(ch.isdigit() for ch in m.group(0))]
    if _codes0:
        from sqlalchemy import or_ as _or
        _conds = []
        for _c in _codes0:
            _like = f"%{_c}%"
            _conds += [AiDocument.title.ilike(_like),
                       AiDocument.rev_code.ilike(_like),
                       AiChunk.text.ilike(_like)]
        _raw.extend(projected.filter(_or(*_conds)).limit(100).all())
    _seen_ids, _dedup = set(), []
    for _r in _raw:
        if _r[0] in _seen_ids:
            continue
        _seen_ids.add(_r[0]); _dedup.append(_r)
    rows = []
    for r in _dedup:
        chunk = SimpleNamespace(
            id=r[0], document_id=r[1], chunk_idx=r[2], text=r[3],
            section_ref=r[4], token_count=r[5], embed_model=r[6],
            embedding=r[7], updated_at=r[8])
        doc = SimpleNamespace(
            id=r[9], source_type=r[10], source_id=r[11], title=r[12],
            rev_code=r[13], internal_route=r[14], machine_id=r[15],
            part_id=r[16], owner_id=r[17])
        rows.append((chunk, doc))
    if not rows:
        return [], 0.0
    query_tokens = tokenize(expanded_query)
    derived = [_derived_for(c, d) for c, d in rows]
    docs_tokens = [(tf, length) for tf, length, _ in derived]
    bm25 = _bm25_scores(query_tokens, docs_tokens)
    qnorm = math.sqrt(sum(float(x) * float(x) for x in query_vec
                          if isinstance(x, (int, float))
                          and math.isfinite(x))) or 1.0
    qunit = [float(x) / qnorm if isinstance(x, (int, float))
             and math.isfinite(x) else 0.0 for x in query_vec]
    cosines = []
    for _, _, unit in derived:
        if len(unit) != len(qunit):
            cosines.append(0.0)
        else:
            value = sum(a * b for a, b in zip(qunit, unit))
            cosines.append(value if math.isfinite(value) else 0.0)

    def ranks(values):
        # Index tiebreak: rows arrive in deterministic SQL order, so
        # equal scores rank identically on every run.
        order = sorted(range(len(values)),
                       key=lambda i: (-values[i], i))
        return {idx: rank + 1 for rank, idx in enumerate(order)}

    bm25_rank, cos_rank = ranks(bm25), ranks(cosines)
    # Term-coverage guard: distinct content terms of the (expanded)
    # query. Hindi expansion terms are content terms, so a Hindi
    # question matching gauge+calibration in an English SOP has
    # coverage 2 and is untouched; a chunk matching ONE rare word
    # of a 3+-term question is capped below the gate no matter how
    # high that word's IDF pushed BM25. Cosine is not capped: a
    # genuine semantic match is not a lexical accident. Single- and
    # two-term queries are exempt (one match is real coverage).
    content_terms = {t for t in query_tokens if t not in _STOPWORDS}
    _query_codes = [m.group(0) for m in re.finditer(
        r"\b[A-Za-z]{2,}(?:-[A-Za-z0-9]+){1,4}\b",
        str(query_text or ""))
        if any(ch.isdigit() for ch in m.group(0))]
    # Exact-code pre-pass (load-test fix): compile each pattern
    # once and scan only the short title/rev identity fields for
    # every row first. The expensive full-text scan (59ms/2000
    # rows) then runs ONLY for codes with no identity match
    # anywhere in the RBAC-prefiltered candidate set: once a
    # record's own title/rev carries the code, a mere mention of
    # that code in another chunk's body no longer earns the 0.9
    # text boost (identity row still ranks first at 0.95/+2.0, so
    # the gate and top rank are unchanged). When NO identity match
    # exists the text scan runs exactly as before, so text-only
    # matches still clear at 0.9 and a fake code still gets no
    # boost at all. All rows here already passed the SQL RBAC
    # prefilter; nothing outside it is ever scanned or leaked.
    _identity = [False] * len(rows)
    _text_patterns = []
    if _query_codes:
        _patterns = [(code, _code_pattern(code))
                     for code in _query_codes]
        _identity_codes = set()
        for i, (_chunk, _doc) in enumerate(rows):
            for code, pattern in _patterns:
                if ((_doc.title
                     and pattern.search(str(_doc.title)))
                        or (_doc.rev_code
                            and pattern.search(str(_doc.rev_code)))):
                    _identity[i] = True
                    _identity_codes.add(code)
        _text_patterns = [pattern for code, pattern in _patterns
                          if code not in _identity_codes]
    fused = []
    for i, (chunk, doc) in enumerate(rows):
        rrf = (1.0 / (RRF_K + bm25_rank[i])
               + 1.0 / (RRF_K + cos_rank[i]))
        # Relevance gate score: vector similarity, boosted by a
        # saturating BM25 term so exact SOP wording matches pass
        # while a single incidental word does not.
        bm25_rel = bm25[i] / (bm25[i] + 8.0) if bm25[i] > 0 else 0.0
        if len(content_terms) >= 3 and bm25_rel > 0:
            matched = content_terms & set(docs_tokens[i][0])
            if len(matched) <= 1:
                bm25_rel = min(bm25_rel, _SINGLE_TERM_BM25_CAP)
        relevance = max(cosines[i], bm25_rel)
        if not math.isfinite(relevance):
            relevance = 0.0
        relevance = min(1.0, max(0.0, relevance))
        # Exact record-code identity beats similarity: a chunk
        # containing the asked code (FPA-2026-000001) in title or
        # text ranks ahead of merely-similar GRN-2026-* chunks
        # and clears the gate on identity, not cosine luck.
        if _identity[i]:
            relevance = max(relevance, 0.95)
            rrf += 2.0
        elif _text_patterns and chunk.text and any(
                pattern.search(str(chunk.text))
                for pattern in _text_patterns):
            relevance = max(relevance, 0.9)
            rrf += 1.0
        fused.append(Retrieved(doc, chunk, relevance, rrf,
                               bm25[i], cosines[i]))
    fused.sort(key=lambda r: (-r.rrf, str(r.document.id),
                              r.chunk.chunk_idx))
    # Dedupe per document across the whole fused list: top-20
    # first let one long SOP fill every slot and starve doc #2.
    seen, kept = set(), []
    for item in fused:
        if item.document.id in seen:
            continue
        seen.add(item.document.id)
        kept.append(item)
        if len(kept) >= keep:
            break
    # Gate on the context actually sent to the LLM, not on a chunk
    # that fusion/diversity dropped: otherwise a strong but excluded
    # chunk could wave through an answer citing only weak evidence.
    best = max((r.score for r in kept), default=0.0)
    # Weak docs are not citable context: drop sub-threshold chunks
    # so the LLM cannot cite (and the answer cannot launder) a doc
    # that never cleared the gate just because another doc did.
    # `best` is preserved for the router's refusal decision; when
    # best < min_score kept is empty and the router refuses anyway.
    kept = [r for r in kept if r.score >= min_score]
    return kept, best
