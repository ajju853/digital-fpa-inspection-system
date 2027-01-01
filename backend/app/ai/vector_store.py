"""Vector store abstraction (Advanced AI V2).

Default backend is ``sqlite_numpy``: exactly the storage the V1
retriever already uses — embeddings as JSON float lists on
ai_chunks.embedding, cosine computed over the RBAC-prefiltered
candidate set. numpy is used when importable (it is NOT a backend
runtime dependency today, so absence degrades to the same pure
Python cosine retriever.py uses, with identical finite-value
guards). Nothing here changes retriever.py behaviour; this module
is the seam a future pgvector/Qdrant migration plugs into.

RBAC WARNING: search() scores whatever candidate_ids it is given.
Callers must pass ids from retriever.prefilter_query (is_current +
role_scope + owner) — searching with candidate_ids=None scores every
stored vector and must only be used offline/admin-side, never to
build an LLM context for a user.

Backends (AI_VECTOR_BACKEND): sqlite_numpy (default) | pgvector |
qdrant. Unknown values fall back to sqlite_numpy; constructing a
store never touches the network or the core DB, and misconfigured
optional backends raise VectorStoreNotConfigured on use, never at
import/startup.
"""
import json
import math
import os
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

try:  # optional acceleration only; not a runtime dependency
    import numpy as _np
except Exception:  # pragma: no cover - depends on environment
    _np = None

__all__ = [
    "VectorHit", "VectorStore", "VectorStoreNotConfigured",
    "NotConfiguredError", "VectorStoreUnavailable",
    "SqliteNumpyVectorStore", "PgVectorStore", "QdrantVectorStore",
    "get_vector_store", "normalise_backend", "BACKENDS",
]

BACKENDS = ("sqlite_numpy", "pgvector", "qdrant")
_ALIASES = {"sqlite": "sqlite_numpy", "numpy": "sqlite_numpy",
            "postgres": "pgvector", "postgresql": "pgvector",
            "pg": "pgvector"}


class VectorStoreNotConfigured(Exception):
    """Optional backend used without its server/config."""


NotConfiguredError = VectorStoreNotConfigured


class VectorStoreUnavailable(Exception):
    """Configured backend unreachable / returned garbage."""


@dataclass
class VectorHit:
    chunk_id: str
    score: float               # cosine similarity, -1..1
    metadata: dict = field(default_factory=dict)


@runtime_checkable
class VectorStore(Protocol):
    backend: str

    def upsert(self, chunk_id, vector, metadata=None) -> None: ...
    def delete(self, chunk_id) -> None: ...
    def search(self, query_vector, limit=6,
               candidate_ids=None) -> list: ...
    def count(self) -> int: ...


def normalise_backend(value) -> str:
    backend = str(value or "sqlite_numpy").strip().lower()
    backend = _ALIASES.get(backend, backend)
    return backend if backend in BACKENDS else "sqlite_numpy"


def _clean_vector(vector) -> list:
    try:
        row = [float(x) for x in vector]
    except (TypeError, ValueError) as exc:
        raise ValueError("vector must be a sequence of numbers") from exc
    if not row or len(row) > 8192 or not all(
            math.isfinite(x) for x in row):
        raise ValueError("vector must be non-empty, finite, <=8192 dims")
    if any(isinstance(x, bool) for x in vector):
        raise ValueError("vector must not contain booleans")
    return row


def _cosine(a, b) -> float:
    """retriever._cosine semantics: bad/NaN vectors score 0, never
    fabricate relevance."""
    if not a or not b or len(a) != len(b):
        return 0.0
    try:
        if not all(isinstance(x, (int, float))
                   and not isinstance(x, bool) and math.isfinite(x)
                   for x in list(a) + list(b)):
            return 0.0
        dot = sum(x * y for x, y in zip(a, b))
        na = math.sqrt(sum(x * x for x in a)) or 1.0
        nb = math.sqrt(sum(y * y for y in b)) or 1.0
        value = dot / (na * nb)
    except (TypeError, ValueError, OverflowError):
        return 0.0
    return value if math.isfinite(value) else 0.0


class SqliteNumpyVectorStore:
    """Default store: ai_chunks.embedding JSON vectors + cosine.

    With a SQLAlchemy session (``db``) it reads/writes the real
    ai_chunks rows the outbox worker maintains (upsert sets
    embedding/vector_ref, delete clears them; chunk rows themselves
    stay owned by the indexer). Without a session it is an ephemeral
    in-memory store (tests / offline tooling). The caller owns
    commit/rollback of the session.
    """

    backend = "sqlite_numpy"

    def __init__(self, db=None):
        self.db = db
        self._memory = {}      # chunk_id -> (vector, metadata)
        self._dim = None

    @property
    def numpy_available(self) -> bool:
        return _np is not None

    def upsert(self, chunk_id, vector, metadata=None) -> None:
        row = _clean_vector(vector)
        if self.db is None:
            if self._dim is None:
                self._dim = len(row)
            elif len(row) != self._dim:
                raise ValueError("vector dimension mismatch")
            self._memory[str(chunk_id)] = (row, dict(metadata or {}))
            return
        from .models import AiChunk
        chunk = self.db.query(AiChunk).filter_by(id=chunk_id).first()
        if chunk is None:
            raise KeyError(f"ai_chunk not found: {chunk_id}")
        chunk.embedding = row
        chunk.vector_ref = f"sqlite_numpy:{chunk_id}"
        if metadata and metadata.get("embed_model"):
            chunk.embed_model = str(metadata["embed_model"])[:128]
        self.db.flush()

    def delete(self, chunk_id) -> None:
        if self.db is None:
            self._memory.pop(str(chunk_id), None)
            return
        from .models import AiChunk
        chunk = self.db.query(AiChunk).filter_by(id=chunk_id).first()
        if chunk is not None:
            chunk.embedding = None
            chunk.vector_ref = None
            self.db.flush()

    def _candidates(self, candidate_ids):
        """[(chunk_id_str, embedding, metadata)] for scoring."""
        if self.db is None:
            items = [(cid, vec, meta)
                     for cid, (vec, meta) in self._memory.items()]
        else:
            from .models import AiChunk
            # JSON columns store Python None as JSON 'null', not SQL
            # NULL, so embedding presence is filtered in Python.
            query = self.db.query(AiChunk)
            if candidate_ids is not None:
                query = query.filter(
                    AiChunk.id.in_(list(candidate_ids)))
            items = [(str(c.id), c.embedding,
                      {"document_id": str(c.document_id),
                       "embed_model": c.embed_model})
                     for c in query.all() if c.embedding]
        if candidate_ids is not None and self.db is None:
            wanted = {str(c) for c in candidate_ids}
            items = [it for it in items if it[0] in wanted]
        return items

    def search(self, query_vector, limit=6, candidate_ids=None) -> list:
        query = _clean_vector(query_vector)
        items = [(cid, vec, meta)
                 for cid, vec, meta in self._candidates(candidate_ids)
                 if vec and len(vec) == len(query)]
        if not items or limit <= 0:
            return []
        scores = self._score_all(query, [vec for _, vec, _ in items])
        hits = [VectorHit(cid, score, meta)
                for (cid, _, meta), score in zip(items, scores)]
        hits.sort(key=lambda h: -h.score)
        return hits[:limit]

    @staticmethod
    def _score_all(query, vectors) -> list:
        if _np is not None:
            try:
                matrix = _np.asarray(vectors, dtype=float)
                q = _np.asarray(query, dtype=float)
                if not _np.isfinite(matrix).all():
                    raise ValueError("non-finite stored vector")
                norms = _np.linalg.norm(matrix, axis=1)
                norms[norms == 0] = 1.0
                q_norm = _np.linalg.norm(q) or 1.0
                return [float(s) for s in
                        (matrix @ q) / (norms * q_norm)]
            except Exception:
                pass    # fall through to the guarded pure-Python path
        return [_cosine(query, vec) for vec in vectors]

    def count(self) -> int:
        if self.db is None:
            return len(self._memory)
        from .models import AiChunk
        return sum(1 for (embedding,) in
                   self.db.query(AiChunk.embedding).all() if embedding)


class PgVectorStore:
    """pgvector backend (PostgreSQL + pgvector extension).

    Ships the DDL/HNSW SQL for the migration; using it without a
    PostgreSQL DSN raises VectorStoreNotConfigured cleanly. With a
    postgres DSN it talks to a dedicated ai_chunk_vectors table via
    SQLAlchemy (created by ensure_schema()/the Alembic migration
    that adopts this backend — never auto-created at app startup).
    """

    backend = "pgvector"

    def __init__(self, dsn=None, dimension=1024):
        self.dsn = dsn or os.environ.get("DATABASE_URL", "")
        self.dimension = int(dimension)
        self._engine = None

    def ddl_statements(self) -> list:
        dim = self.dimension
        return [
            "CREATE EXTENSION IF NOT EXISTS vector",
            ("CREATE TABLE IF NOT EXISTS ai_chunk_vectors ("
             "chunk_id UUID PRIMARY KEY, "
             f"embedding vector({dim}) NOT NULL, "
             "metadata JSONB NOT NULL DEFAULT '{}'::jsonb)"),
            ("CREATE INDEX IF NOT EXISTS ix_ai_chunk_vectors_hnsw "
             "ON ai_chunk_vectors USING hnsw "
             "(embedding vector_cosine_ops)"),
        ]

    # Cosine distance operator <=> ; score = 1 - distance.
    SEARCH_SQL = (
        "SELECT chunk_id, 1 - (embedding <=> CAST(:q AS vector)) "
        "AS score, metadata FROM ai_chunk_vectors "
        "WHERE (:filter_ids = false OR chunk_id = ANY(:ids)) "
        "ORDER BY embedding <=> CAST(:q AS vector) LIMIT :limit")
    UPSERT_SQL = (
        "INSERT INTO ai_chunk_vectors (chunk_id, embedding, metadata) "
        "VALUES (:id, CAST(:vec AS vector), CAST(:meta AS jsonb)) "
        "ON CONFLICT (chunk_id) DO UPDATE SET "
        "embedding = EXCLUDED.embedding, metadata = EXCLUDED.metadata")
    DELETE_SQL = "DELETE FROM ai_chunk_vectors WHERE chunk_id = :id"

    def _require_engine(self):
        if not str(self.dsn).startswith(("postgresql", "postgres")):
            raise VectorStoreNotConfigured(
                "AI_VECTOR_BACKEND=pgvector requires a PostgreSQL "
                "DATABASE_URL with the pgvector extension; current "
                "database is not PostgreSQL. Use sqlite_numpy or "
                "provision pgvector (see ddl_statements()).")
        if self._engine is None:
            from sqlalchemy import create_engine
            self._engine = create_engine(self.dsn, pool_pre_ping=True)
        return self._engine

    def ensure_schema(self) -> None:
        from sqlalchemy import text
        engine = self._require_engine()
        with engine.begin() as conn:
            for statement in self.ddl_statements():
                conn.execute(text(statement))

    def upsert(self, chunk_id, vector, metadata=None) -> None:
        from sqlalchemy import text
        row = _clean_vector(vector)
        engine = self._require_engine()
        with engine.begin() as conn:
            conn.execute(text(self.UPSERT_SQL), {
                "id": str(chunk_id),
                "vec": "[" + ",".join(repr(x) for x in row) + "]",
                "meta": json.dumps(metadata or {})})

    def delete(self, chunk_id) -> None:
        from sqlalchemy import text
        engine = self._require_engine()
        with engine.begin() as conn:
            conn.execute(text(self.DELETE_SQL), {"id": str(chunk_id)})

    def search(self, query_vector, limit=6, candidate_ids=None) -> list:
        from sqlalchemy import text
        query = _clean_vector(query_vector)
        engine = self._require_engine()
        ids = [str(c) for c in candidate_ids] \
            if candidate_ids is not None else []
        with engine.connect() as conn:
            rows = conn.execute(text(self.SEARCH_SQL), {
                "q": "[" + ",".join(repr(x) for x in query) + "]",
                "filter_ids": candidate_ids is not None,
                "ids": ids, "limit": int(limit)}).fetchall()
        return [VectorHit(str(r[0]), float(r[1]), dict(r[2] or {}))
                for r in rows]

    def count(self) -> int:
        from sqlalchemy import text
        engine = self._require_engine()
        with engine.connect() as conn:
            return int(conn.execute(text(
                "SELECT count(*) FROM ai_chunk_vectors")).scalar())


class QdrantVectorStore:
    """Qdrant HTTP adapter (interface; no call at construction).

    Point id = chunk id (UUID string, which Qdrant accepts natively),
    payload = metadata. ``opener`` is injectable so tests never touch
    the network. Default endpoint is loopback; plant vectors must
    not leave the factory network.
    """

    backend = "qdrant"

    def __init__(self, base_url=None, collection="fpa_ai_chunks",
                 api_key=None, timeout=5.0, opener=None):
        self.base_url = str(
            base_url or os.environ.get("AI_QDRANT_URL")
            or "http://127.0.0.1:6333").strip().rstrip("/")
        self.collection = str(collection)
        self.api_key = api_key or os.environ.get("AI_QDRANT_API_KEY")
        self.timeout = float(timeout)
        self._opener = opener

    # Payload builders are pure functions (unit-testable offline).
    def upsert_payload(self, chunk_id, vector, metadata=None) -> dict:
        return {"points": [{
            "id": str(chunk_id), "vector": _clean_vector(vector),
            "payload": dict(metadata or {})}]}

    def search_payload(self, query_vector, limit=6,
                       candidate_ids=None) -> dict:
        payload = {"vector": _clean_vector(query_vector),
                   "limit": int(limit), "with_payload": True}
        if candidate_ids is not None:
            payload["filter"] = {"must": [{
                "has_id": [str(c) for c in candidate_ids]}]}
        return payload

    def _request(self, method, path, payload=None):
        from urllib.parse import urlparse
        parsed = urlparse(self.base_url)
        from ..config import ollama_url_is_loopback
        if parsed.scheme not in ("http", "https") or not parsed.hostname \
                or parsed.username or parsed.password \
                or not ollama_url_is_loopback(self.base_url):
            raise VectorStoreNotConfigured(
                f"invalid AI_QDRANT_URL: {self.base_url!r}")
        req = urllib.request.Request(
            self.base_url + path,
            data=json.dumps(payload).encode() if payload is not None
            else None,
            headers={"Content-Type": "application/json",
                     **({"api-key": self.api_key}
                        if self.api_key else {})},
            method=method)
        opener = self._opener or urllib.request.build_opener()
        try:
            with opener.open(req, timeout=self.timeout) as resp:
                raw = resp.read(8 * 1024 * 1024 + 1)
        except Exception as exc:
            raise VectorStoreUnavailable(
                f"Qdrant unavailable: {exc}") from exc
        if len(raw) > 8 * 1024 * 1024:
            raise VectorStoreUnavailable("Qdrant response too large")
        try:
            out = json.loads(raw.decode() or "{}")
        except Exception as exc:
            raise VectorStoreUnavailable(
                "Qdrant returned malformed JSON") from exc
        if not isinstance(out, dict):
            raise VectorStoreUnavailable("Qdrant returned malformed JSON")
        return out

    def upsert(self, chunk_id, vector, metadata=None) -> None:
        self._request(
            "PUT", f"/collections/{self.collection}/points",
            self.upsert_payload(chunk_id, vector, metadata))

    def delete(self, chunk_id) -> None:
        self._request(
            "POST", f"/collections/{self.collection}/points/delete",
            {"points": [str(chunk_id)]})

    def search(self, query_vector, limit=6, candidate_ids=None) -> list:
        out = self._request(
            "POST", f"/collections/{self.collection}/points/search",
            self.search_payload(query_vector, limit, candidate_ids))
        result = out.get("result")
        if not isinstance(result, list):
            raise VectorStoreUnavailable("Qdrant search malformed")
        hits = []
        for item in result:
            if not isinstance(item, dict) or "id" not in item:
                raise VectorStoreUnavailable("Qdrant search malformed")
            hits.append(VectorHit(
                str(item["id"]), float(item.get("score") or 0.0),
                dict(item.get("payload") or {})))
        return hits

    def count(self) -> int:
        out = self._request(
            "POST", f"/collections/{self.collection}/points/count",
            {"exact": True})
        result = out.get("result") or {}
        return int(result.get("count") or 0)


def get_vector_store(settings=None, db=None, backend=None):
    """Factory from AI_VECTOR_BACKEND (default sqlite_numpy).

    Never raises for a bad backend name and never connects: optional
    backends fail cleanly on first use if unconfigured, so core FPA
    startup can never be blocked by vector-store config.
    """
    if backend is None:
        if settings is None:
            from ..config import get_settings
            settings = get_settings()
        backend = getattr(settings, "ai_vector_backend", None) \
            or os.environ.get("AI_VECTOR_BACKEND")
    backend = normalise_backend(backend)
    if backend == "pgvector":
        dsn = getattr(settings, "database_url", None) \
            if settings is not None else None
        return PgVectorStore(dsn=dsn)
    if backend == "qdrant":
        url = getattr(settings, "ai_qdrant_url", "") \
            if settings is not None else ""
        return QdrantVectorStore(base_url=url or None)
    return SqliteNumpyVectorStore(db=db)
