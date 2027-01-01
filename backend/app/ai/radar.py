"""Similar-defect Radar (AI V2): cosine over CLOSED NCR embeddings.

Hint only — the result suggests prior closed lessons for a QE/QM to
open; it never creates, closes or verdicts anything. Candidates go
through the retriever's hard SQL RBAC prefilter for the caller, so
an unpermitted chunk can never surface here either.
"""
import math
from datetime import datetime, timedelta, timezone

from .cross_lingual import expand_query
from .retriever import _cosine, prefilter_query

MIN_QUERY_CHARS = 15
# Minimum pure-cosine floor (M5): without it the radar returned the
# "least unrelated" closed NCRs as hints for any query. 0.35 matches
# the AI_MIN_SCORE default, but note that gate is cosine OR a BM25
# boost, so as a pure-cosine floor this is the stricter of the two;
# the router passes settings.ai_min_score so operator tuning of the
# relevance floor moves the radar floor with it. Below-floor hints
# are dropped entirely (empty list = honest "no similar defect").
RADAR_MIN_COSINE = 0.35


def similar_defects(db, user, query_text, client, machine_id=None,
                    part_id=None, window_days=90, limit=10,
                    min_score=None):
    """Ranked closed-NCR hints. Raises ValueError on short query;
    AiUnavailable propagates from client.embed (router -> 503)."""
    query_text = (query_text or "").strip()
    if len(query_text) < MIN_QUERY_CHARS:
        raise ValueError(
            f"query must be at least {MIN_QUERY_CHARS} characters")
    window_days = max(1, min(int(window_days or 90), 366))
    limit = max(1, min(int(limit or 10), 25))
    from .models import AiChunk, AiDocument
    # Deterministic order before the cap (newest first), same rule
    # as retriever.retrieve: unordered LIMIT = arbitrary subset.
    # Embed-model filter also in SQL before the cap.
    # Window filter JOINED before the 2000 cap: previously the cap
    # took the newest 2000 chunks plant-wide and the window filter
    # ran after, so out-of-window NCRs crowded recent closed NCRs
    # out of the candidate set entirely.
    from ..ncr_models import NcrRecord
    from sqlalchemy import String, cast, func as _func
    since = datetime.now(timezone.utc) - timedelta(days=window_days)
    query = prefilter_query(db, user, machine_id, part_id,
                            source_types=["NCR"])
    embed_model = getattr(client, "embed_model", None)
    if embed_model:
        query = query.filter(AiChunk.embed_model == embed_model)
    # Dash-insensitive id match: SQLite stores Uuid as 32-char hex,
    # source_id is the dashed str(uuid); Postgres casts dashed.
    query = (query.join(
        NcrRecord,
        _func.replace(cast(NcrRecord.id, String), "-", "")
        == _func.replace(AiDocument.source_id, "-", ""))
        .filter(NcrRecord.ncr_kind == "INTERNAL_NCR",
                NcrRecord.status == "CLOSED",
                NcrRecord.closed_at.isnot(None),
                NcrRecord.closed_at >= since))
    rows = (query.order_by(AiDocument.updated_at.desc(),
                           AiDocument.id, AiChunk.chunk_idx,
                           AiChunk.id)
            .limit(2000).all())
    if not rows:
        return []
    import uuid as _uuid
    _ids = set()
    for _c, d in rows:
        try:
            _ids.add(_uuid.UUID(str(d.source_id)))
        except (ValueError, AttributeError):
            continue
    closed = {str(rec.id): rec for rec in db.query(NcrRecord).filter(
        NcrRecord.id.in_(_ids)).all()}
    rows = [(c, d) for c, d in rows if d.source_id in closed]
    if not rows:
        return []
    # Same HI/Hinglish/MR -> English expansion as chat retrieval,
    # so a Hindi defect description can match English NCR lessons.
    query_vec = client.embed([expand_query(query_text)[:4000]])[0]
    best = {}
    for chunk, doc in rows:
        score = _cosine(query_vec, chunk.embedding or [])
        if not math.isfinite(score):
            score = 0.0
        current = best.get(doc.id)
        if current is None or score > current[0]:
            best[doc.id] = (score, chunk, doc)
    floor = RADAR_MIN_COSINE if min_score is None else float(min_score)
    ranked = sorted(
        (item for item in best.values() if item[0] >= floor),
        key=lambda item: -item[0])[:limit]
    out = []
    for score, chunk, doc in ranked:
        rec = closed[doc.source_id]
        out.append({
            "ncr_id": doc.source_id,
            "ncr_number": rec.ncr_number,
            "title": doc.title,
            "severity": rec.severity,
            "closed_at": rec.closed_at.isoformat()
            if rec.closed_at else None,
            "machine_id": str(doc.machine_id) if doc.machine_id
            else None,
            "part_id": str(doc.part_id) if doc.part_id else None,
            "score": round(float(score), 4),
            "snippet": " ".join((chunk.text or "").split())[:280],
            "internal_route": f"/ncr?id={doc.source_id}",
            "hint_only": True})
    return out
