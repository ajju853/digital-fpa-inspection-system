"""Similar-defect Radar (AI V2): cosine over CLOSED NCR embeddings.

Hint only — the result suggests prior closed lessons for a QE/QM to
open; it never creates, closes or verdicts anything. Candidates go
through the retriever's hard SQL RBAC prefilter for the caller, so
an unpermitted chunk can never surface here either.
"""
import math
from datetime import datetime, timedelta, timezone

from .retriever import _cosine, prefilter_query

MIN_QUERY_CHARS = 15


def similar_defects(db, user, query_text, client, machine_id=None,
                    part_id=None, window_days=90, limit=10):
    """Ranked closed-NCR hints. Raises ValueError on short query;
    AiUnavailable propagates from client.embed (router -> 503)."""
    query_text = (query_text or "").strip()
    if len(query_text) < MIN_QUERY_CHARS:
        raise ValueError(
            f"query must be at least {MIN_QUERY_CHARS} characters")
    window_days = max(1, min(int(window_days or 90), 366))
    limit = max(1, min(int(limit or 10), 25))
    rows = (prefilter_query(db, user, machine_id, part_id,
                            source_types=["NCR"]).limit(2000).all())
    if not rows:
        return []
    # Window on the NCR's closed_at (extractor only indexes CLOSED
    # internal NCRs; re-check status here as defence in depth).
    from ..ncr_models import NcrRecord
    since = datetime.now(timezone.utc) - timedelta(days=window_days)
    closed = {}
    for rec in db.query(NcrRecord).filter(
            NcrRecord.ncr_kind == "INTERNAL_NCR",
            NcrRecord.status == "CLOSED",
            NcrRecord.closed_at.isnot(None),
            NcrRecord.closed_at >= since).all():
        closed[str(rec.id)] = rec
    rows = [(c, d) for c, d in rows if d.source_id in closed]
    embed_model = getattr(client, "embed_model", None)
    if embed_model:
        rows = [(c, d) for c, d in rows
                if c.embed_model == embed_model]
    if not rows:
        return []
    query_vec = client.embed([query_text[:4000]])[0]
    best = {}
    for chunk, doc in rows:
        score = _cosine(query_vec, chunk.embedding or [])
        if not math.isfinite(score):
            score = 0.0
        current = best.get(doc.id)
        if current is None or score > current[0]:
            best[doc.id] = (score, chunk, doc)
    ranked = sorted(best.values(), key=lambda item: -item[0])[:limit]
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
