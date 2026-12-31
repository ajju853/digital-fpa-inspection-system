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
from collections import Counter
from dataclasses import dataclass

from sqlalchemy import and_, or_

from .cross_lingual import expand_query
from .models import ALL_ROLES, AiChunk, AiDocument
from .ollama_client import tokenize

RRF_K = 60
CANDIDATE_CAP = 2000
KEEP_TOP = 6
FUSE_TOP = 20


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
            AiDocument.source_type != "INSPECTION",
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
    """Okapi BM25 (k1=1.5, b=0.75) over the prefiltered candidates."""
    n = len(docs_tokens)
    if n == 0 or not query_tokens:
        return [0.0] * n
    avg_len = sum(len(d) for d in docs_tokens) / n or 1.0
    df = Counter()
    for tokens in docs_tokens:
        df.update(set(tokens))
    scores = []
    for tokens in docs_tokens:
        tf = Counter(tokens)
        length = len(tokens) or 1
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
    rows = (query.order_by(AiDocument.updated_at.desc(),
                           AiDocument.id, AiChunk.chunk_idx,
                           AiChunk.id)
            .limit(CANDIDATE_CAP).all())
    if not rows:
        return [], 0.0
    query_tokens = tokenize(expanded_query)
    docs_tokens = [tokenize(c.text) for c, _ in rows]
    bm25 = _bm25_scores(query_tokens, docs_tokens)
    cosines = [_cosine(query_vec, c.embedding or []) for c, _ in rows]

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
    fused = []
    for i, (chunk, doc) in enumerate(rows):
        rrf = (1.0 / (RRF_K + bm25_rank[i])
               + 1.0 / (RRF_K + cos_rank[i]))
        # Relevance gate score: vector similarity, boosted by a
        # saturating BM25 term so exact SOP wording matches pass
        # while a single incidental word does not.
        bm25_rel = bm25[i] / (bm25[i] + 8.0) if bm25[i] > 0 else 0.0
        if len(content_terms) >= 3 and bm25_rel > 0:
            matched = content_terms & set(docs_tokens[i])
            if len(matched) <= 1:
                bm25_rel = min(bm25_rel, _SINGLE_TERM_BM25_CAP)
        relevance = max(cosines[i], bm25_rel)
        if not math.isfinite(relevance):
            relevance = 0.0
        relevance = min(1.0, max(0.0, relevance))
        fused.append(Retrieved(doc, chunk, relevance, rrf,
                               bm25[i], cosines[i]))
    fused.sort(key=lambda r: (-r.rrf, str(r.document.id),
                              r.chunk.chunk_idx))
    top = fused[:FUSE_TOP]
    # One chunk per document in the final context (diversity + the
    # citation list stays readable), best chunk wins.
    seen, kept = set(), []
    for item in top:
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
