"""Bounded in-process caches for the AI copilot.

Two deliberately conservative caches:

* Query-embedding cache: same expanded query + embed model returns
  the same vector. No user data beyond a hash key is retained.
* Exact-answer cache: keyed by user id (never shared across users,
  so RBAC/owner scope can never leak), context, language, model,
  prompt version and a corpus fingerprint. Any index change changes
  the fingerprint and therefore the key; TTL is a second guard.

Semantic/near-duplicate answer caching is intentionally NOT used:
in a quality system a paraphrase can change machine/part/revision
meaning, and a wrong-but-plausible cached answer is worse than a
slow correct one.
"""
import copy
import hashlib
import threading
import time
from collections import OrderedDict


class _LruTtl:
    def __init__(self, max_items, ttl_seconds):
        self.max_items = max(1, int(max_items))
        self.ttl = max(0.0, float(ttl_seconds))
        self._items = OrderedDict()
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0

    def get(self, key):
        if self.ttl <= 0:
            return None
        now = time.monotonic()
        with self._lock:
            item = self._items.get(key)
            if item is None:
                self.misses += 1
                return None
            expires, value = item
            if expires <= now:
                del self._items[key]
                self.misses += 1
                return None
            self._items.move_to_end(key)
            self.hits += 1
            return copy.deepcopy(value)

    def put(self, key, value, ttl_seconds=None):
        if self.ttl <= 0:
            return
        with self._lock:
            ttl = self.ttl if ttl_seconds is None else max(0.0, float(ttl_seconds))
            self._items[key] = (time.monotonic() + ttl,
                                copy.deepcopy(value))
            self._items.move_to_end(key)
            while len(self._items) > self.max_items:
                self._items.popitem(last=False)

    def clear(self):
        with self._lock:
            self._items.clear()
            self.hits = self.misses = 0

    def stats(self):
        with self._lock:
            total = self.hits + self.misses
            return {"items": len(self._items), "hits": self.hits,
                    "misses": self.misses,
                    "hit_rate": (round(self.hits / total, 4)
                                 if total else None)}


# Query embeddings are deterministic per model; 512 x 1024 floats is
# a few MB and covers repeated chips/questions across a shift.
_embedding_cache = _LruTtl(512, 3600)
_answer_cache = _LruTtl(256, 1800)


def _key(*parts):
    raw = "\x1f".join(str(p or "") for p in parts)
    return hashlib.sha256(raw.encode()).hexdigest()


def get_embedding(model, text):
    return _embedding_cache.get(_key(model, text))


def put_embedding(model, text, vector):
    _embedding_cache.put(_key(model, text), list(vector))


def answer_key(*, user_id, roles, context, language, question,
               chat_model, embed_model, prompt_version, fingerprint):
    return _key(user_id, ",".join(sorted(roles or [])), context,
                str(language or "en").lower(), " ".join(str(question or "").lower().split()),
                chat_model, embed_model, prompt_version, fingerprint)


def get_answer(key, ttl_seconds=None):
    # TTL is fixed at construction for the process; ttl_seconds=0
    # is the operator kill-switch checked by the caller.
    if ttl_seconds is not None and float(ttl_seconds) <= 0:
        return None
    return _answer_cache.get(key)


def put_answer(key, value, ttl_seconds=None):
    if ttl_seconds is not None and float(ttl_seconds) <= 0:
        return
    _answer_cache.put(key, value, ttl_seconds=ttl_seconds)


def cache_stats():
    return {"embedding": _embedding_cache.stats(),
            "answer": _answer_cache.stats()}


def clear_caches():
    _embedding_cache.clear()
    _answer_cache.clear()
