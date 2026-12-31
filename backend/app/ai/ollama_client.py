"""Loopback-only Ollama client (stdlib urllib, zero new deps) + mock.

Failure contract: any connection/timeout/HTTP error, or a
non-loopback OLLAMA_BASE_URL, raises AiUnavailable; the router maps
it to 503 AI_UNAVAILABLE. Core FPA routes never call this module.
"""
import hashlib
import json
import math
import re
import urllib.error
import urllib.request

from ..config import get_settings, ollama_url_is_loopback


class AiUnavailable(Exception):
    """Ollama unreachable/misconfigured -> 503, never a guess."""


_TOKEN_RE = re.compile(r"[a-z0-9]+|[\u0900-\u097F]+")


def tokenize(text: str) -> list:
    return _TOKEN_RE.findall((text or "").lower())


class OllamaClient:
    def __init__(self, settings=None):
        self.settings = settings or get_settings()
        self.base_url = self.settings.ollama_base_url
        self.chat_model = self.settings.ai_chat_model
        self.embed_model = self.settings.ai_embed_model
        self.timeout = float(self.settings.ai_timeout_seconds)

    def _require_loopback(self):
        if not ollama_url_is_loopback(self.base_url):
            raise AiUnavailable(
                "OLLAMA_BASE_URL is not loopback; refusing to send "
                "plant data off-host")

    def _post(self, path, payload, timeout=None):
        self._require_loopback()
        req = urllib.request.Request(
            self.base_url + path,
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(
                    req, timeout=timeout or self.timeout) as resp:
                return json.loads(resp.read().decode() or "{}")
        except Exception as exc:  # URLError/timeout/HTTP/JSON
            raise AiUnavailable(f"Ollama unavailable: {exc}") from exc

    def health(self) -> bool:
        try:
            self._require_loopback()
            req = urllib.request.Request(self.base_url + "/api/tags")
            with urllib.request.urlopen(req, timeout=2) as resp:
                return resp.status == 200
        except Exception:
            return False

    def chat(self, messages) -> str:
        out = self._post("/api/chat", {
            "model": self.chat_model, "messages": messages,
            "stream": False,
            "options": {"temperature": 0.1, "num_predict": 768}})
        text = ((out.get("message") or {}).get("content") or "").strip()
        if not text:
            raise AiUnavailable("Ollama returned an empty response")
        return text

    def embed(self, texts) -> list:
        out = self._post("/api/embed", {
            "model": self.embed_model, "input": list(texts)})
        vectors = out.get("embeddings") or []
        if len(vectors) != len(texts):
            raise AiUnavailable("Ollama embed returned wrong count")
        return [[float(x) for x in v] for v in vectors]


_MOCK_DIM = 128


def _mock_vector(text: str) -> list:
    """Deterministic hashed bag-of-words embedding (tests/CI only).

    Lexical overlap => cosine similarity, so retrieval/refusal gates
    behave honestly without a GPU. Not a semantic model.
    """
    vec = [0.0] * _MOCK_DIM
    for tok in tokenize(text):
        digest = hashlib.sha256(tok.encode()).digest()
        vec[int.from_bytes(digest[:2], "big") % _MOCK_DIM] += 1.0
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


class MockOllamaClient:
    """Deterministic stand-in used when AI_MOCK=1 (CI/tests/demo).

    Answers are assembled ONLY from the fenced retrieved context and
    the deterministic stats block the router supplies — it invents
    no numbers, specs or verdicts, mirroring the real prompt rules.
    """

    def __init__(self, settings=None):
        self.settings = settings or get_settings()
        self.chat_model = self.settings.ai_chat_model + " (mock)"
        self.embed_model = self.settings.ai_embed_model + " (mock)"

    def health(self) -> bool:
        return True

    def embed(self, texts) -> list:
        return [_mock_vector(t) for t in texts]

    def chat(self, messages) -> str:
        prompt = "\n".join(m.get("content", "") for m in messages)
        sources = re.findall(
            r"\[SRC-(\d+)[^\]]*\]\s*(.*?)(?=\[SRC-\d+|</retrieved_context>)",
            prompt, flags=re.S)
        # Last block wins: the mode instruction itself mentions
        # "<sql_stats>" inline before the real block (a naive first
        # match would swallow the instruction + retrieved context
        # into the stats), and any earlier fenced text must never
        # supply the numbers. build_messages appends the genuine
        # SQL stats block, tags on their own lines, after the
        # retrieved context — anchor on that shape, take the last.
        stats_blocks = re.findall(
            r"(?m)^<sql_stats>\n(.*?)\n</sql_stats>$", prompt, re.S)
        stats = stats_blocks[-1] if stats_blocks else None
        mode = re.search(r"MODE:\s*(\w+)", prompt)
        mode = mode.group(1) if mode else "CHAT"
        if mode == "DRAFT_SHIFT_BRIEF" and stats:
            lines = [ln.strip() for ln in stats.strip().splitlines()
                     if ln.strip()]
            return "Shift brief (draft): " + "; ".join(lines) + "."
        if not sources:
            return "INSUFFICIENT_EVIDENCE"
        cites = " ".join(f"[SRC-{n}]" for n, _ in sources[:3])
        snippet = " ".join(sources[0][1].split())[:280]
        if mode == "DRAFT_NCR_5WHY":
            return "\n".join([
                f"W1 Problem observed as recorded in evidence {cites}.",
                f"W2 Contributing condition to verify against {cites}.",
                "W3 [Verify on machine — no PLC log in RAG] check the "
                "process setting named in the evidence.",
                f"W4 Prior lesson / checklist gap cited in {cites}.",
                "W5 Proposed check: confirm whether the startup SOP "
                f"needs an update {cites}.",
            ])
        if mode == "DRAFT_SCAR_TRIAGE":
            return (f"Supplier reply summary (draft): {snippet} {cites} "
                    "Missing items are flagged separately for QE/QM "
                    "verification; do not close the SCAR from this draft.")
        return (f"Based on current approved records: {snippet} {cites}")


def get_client(settings=None):
    settings = settings or get_settings()
    if getattr(settings, "ai_mock", False):
        return MockOllamaClient(settings)
    return OllamaClient(settings)
