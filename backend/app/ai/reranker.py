"""Optional cross-encoder reranker adapter (Advanced AI V2).

Contract: rerank the retriever's fused top-30 down to the top-6
that enter the LLM context. AI_RERANKER_ENABLED=0 (default) means
identity/RRF order — today's behaviour, zero new dependency. When
enabled but the reranker service is unconfigured, unreachable, slow
or returns garbage, every path falls back to that same RRF order:
a reranker outage must never crash or block a copilot answer, it
only loses the reranking quality bump.

The HTTP adapter speaks the common local cross-encoder shape
(POST {query, texts, model?} -> [{index, score}] or
{results: [{index, score}]}, e.g. a loopback TEI /rerank service).
Loopback only, like Ollama: chunk text is plant data.
"""
import json
import logging
import os
import urllib.request
from typing import Protocol, runtime_checkable

from ..config import ollama_url_is_loopback

logger = logging.getLogger(__name__)

__all__ = [
    "Reranker", "IdentityReranker", "HttpReranker",
    "get_reranker", "rerank_candidates",
    "CANDIDATE_CAP", "KEEP_TOP",
]

CANDIDATE_CAP = 30     # fused candidates considered for reranking
KEEP_TOP = 6           # candidates kept for the LLM context


@runtime_checkable
class Reranker(Protocol):
    def rerank(self, query, candidates, top_n=KEEP_TOP) -> list: ...


def _rrf_order(candidates) -> list:
    """Identity fallback: RRF order when candidates carry .rrf
    (retriever.Retrieved), else the caller's order unchanged."""
    items = list(candidates)
    if items and all(isinstance(getattr(c, "rrf", None), (int, float))
                     and not isinstance(getattr(c, "rrf", None), bool)
                     for c in items):
        return sorted(items, key=lambda c: -c.rrf)   # stable
    return items


class IdentityReranker:
    """Default: no reranking, RRF order, top_n slice."""

    def rerank(self, query, candidates, top_n=KEEP_TOP) -> list:
        return _rrf_order(candidates)[:max(0, int(top_n))]


def _candidate_text(candidate) -> str:
    if isinstance(candidate, str):
        return candidate
    if isinstance(candidate, dict):
        return str(candidate.get("text") or "")
    chunk = getattr(candidate, "chunk", None)
    if chunk is not None and getattr(chunk, "text", None):
        return str(chunk.text)
    return str(getattr(candidate, "text", "") or "")


class HttpReranker:
    """Loopback cross-encoder service with identity fallback."""

    def __init__(self, base_url, model="", timeout=5.0, opener=None,
                 fallback=None):
        self.base_url = str(base_url or "").strip().rstrip("/")
        self.model = str(model or "")
        self.timeout = float(timeout)
        self._opener = opener
        self._fallback = fallback or IdentityReranker()

    def _endpoint(self) -> str:
        # Accept a service root (append /rerank) or a full endpoint.
        if self.base_url.endswith("/rerank"):
            return self.base_url
        return self.base_url + "/rerank"

    def rerank(self, query, candidates, top_n=KEEP_TOP) -> list:
        items = list(candidates)
        top_n = max(0, int(top_n))
        if not items or top_n == 0:
            return []
        try:
            if not ollama_url_is_loopback(self.base_url):
                raise ValueError("reranker URL is not loopback")
            payload = {"query": str(query),
                       "texts": [_candidate_text(c) for c in items]}
            if self.model:
                payload["model"] = self.model
            req = urllib.request.Request(
                self._endpoint(),
                data=json.dumps(payload).encode(),
                headers={"Content-Type": "application/json"},
                method="POST")
            opener = self._opener or urllib.request.build_opener()
            with opener.open(req, timeout=self.timeout) as resp:
                raw = resp.read(4 * 1024 * 1024 + 1)
            if len(raw) > 4 * 1024 * 1024:
                raise ValueError("reranker response too large")
            out = json.loads(raw.decode() or "null")
            results = out.get("results") if isinstance(out, dict) else out
            if not isinstance(results, list) or not results:
                raise ValueError("reranker returned no results")
            scored = []
            seen = set()
            for entry in results:
                if not isinstance(entry, dict):
                    raise ValueError("reranker result malformed")
                index = entry.get("index")
                score = entry.get("score")
                if isinstance(index, bool) \
                        or not isinstance(index, int) \
                        or not 0 <= index < len(items) \
                        or index in seen \
                        or isinstance(score, bool) \
                        or not isinstance(score, (int, float)):
                    raise ValueError("reranker result malformed")
                seen.add(index)
                scored.append((float(score), index))
            scored.sort(key=lambda pair: -pair[0])
            ranked = [items[index] for _, index in scored]
            # A partial ranking must not silently drop candidates:
            # append the unranked remainder in RRF order.
            ranked_ids = {id(c) for c in ranked}
            ranked.extend(c for c in _rrf_order(items)
                          if id(c) not in ranked_ids)
            return ranked[:top_n]
        except Exception:
            logger.warning(
                "AI reranker unavailable/malformed; falling back to "
                "RRF order", exc_info=True)
            return self._fallback.rerank(query, items, top_n)


def get_reranker(settings=None):
    """Factory: identity unless AI_RERANKER_ENABLED=1 AND a loopback
    AI_RERANKER_URL is configured. Never raises."""
    if settings is None:
        from ..config import get_settings
        settings = get_settings()
    enabled = getattr(settings, "ai_reranker_enabled", None)
    if enabled is None:
        enabled = os.environ.get("AI_RERANKER_ENABLED", "0") \
            .strip().lower() in ("1", "true", "yes", "on")
    if not enabled:
        return IdentityReranker()
    url = getattr(settings, "ai_reranker_url", "") \
        or os.environ.get("AI_RERANKER_URL", "")
    if not url or not ollama_url_is_loopback(url):
        logger.warning(
            "AI_RERANKER_ENABLED=1 but AI_RERANKER_URL is unset or "
            "non-loopback; using identity/RRF order")
        return IdentityReranker()
    return HttpReranker(
        url, model=getattr(settings, "ai_reranker_model", "") or "")


def rerank_candidates(query, candidates, top_n=KEEP_TOP,
                      settings=None, reranker=None,
                      candidate_cap=CANDIDATE_CAP) -> list:
    """Top-30 -> top-6 convenience wrapper. Never raises: any
    reranker failure degrades to identity/RRF order."""
    items = list(candidates)[:max(0, int(candidate_cap))]
    try:
        active = reranker or get_reranker(settings)
        return list(active.rerank(query, items, top_n))[:top_n]
    except Exception:
        logger.warning("AI rerank failed; RRF order", exc_info=True)
        return IdentityReranker().rerank(query, items, top_n)
