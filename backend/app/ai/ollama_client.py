"""Loopback-only Ollama client (stdlib urllib, zero new deps) + mock.

Failure contract: any connection/timeout/HTTP error, or a
non-loopback OLLAMA_BASE_URL, raises AiUnavailable; the router maps
it to 503 AI_UNAVAILABLE. Core FPA routes never call this module.
"""
import hashlib
import json
import math
import re
import time
import urllib.error
import urllib.request

from ..config import get_settings, ollama_url_is_loopback


class AiUnavailable(Exception):
    """Ollama unreachable/misconfigured -> 503, never a guess."""


# Alias: V2 infra/integrator code may use the longer name.
AiUnavailableError = AiUnavailable


# Devanagari block minus danda/double-danda (U+0964/0965: sentence
# punctuation that used to glue itself to the last word, so
# "टॉर्क।" never matched "टॉर्क") and minus Devanagari digits
# (normalised to ASCII below so "कैविटी २" overlaps "cavity 2").
_TOKEN_RE = re.compile(r"[a-z0-9]+|[\u0900-\u0963\u0970-\u097F]+")
_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

# Pin the context window (M9): Ollama's default num_ctx varies by
# model/version, and with truncate left on it silently drops the
# head of an over-long prompt — which is where the system rules and
# retrieved evidence live. 8192 fits the capped prompt (<=6 chunks)
# on the target models; truncate=False makes overflow an explicit
# error instead of a silently ungrounded answer.
NUM_CTX = 4096  # default; AI_NUM_CTX overrides (pinned per process)


def tokenize(text: str) -> list:
    """Lexical tokens for BM25 + the mock embedding.

    Devanagari normalisation so spelling variants of the same word
    meet: ZWJ/ZWNJ dropped, nukta dropped (गेज़=गेज), chandrabindu
    folded to anusvara (जाँच=जांच), Marathi candra signs folded to
    the Hindi signs (कॅलिब्रेशन=कैलिब्रेशन), Devanagari digits to
    ASCII. Applied identically to queries and chunk text."""
    cleaned = (text or "").lower().translate(_DEVANAGARI_DIGITS)
    cleaned = (cleaned.replace("\u200c", "").replace("\u200d", "")
               .replace("\u093c", "")          # nukta
               .replace("\u0901", "\u0902")    # chandrabindu->anusvara
               .replace("\u0945", "\u0948")    # ॅ -> ै
               .replace("\u090d", "\u0910"))   # ऍ -> ऐ
    return _TOKEN_RE.findall(cleaned)


class OllamaClient:
    def __init__(self, settings=None):
        self.settings = settings or get_settings()
        self.base_url = self.settings.ollama_base_url
        self.chat_model = self.settings.ai_chat_model
        self.embed_model = self.settings.ai_embed_model
        self.timeout = float(self.settings.ai_timeout_seconds)
        self.num_ctx = int(getattr(self.settings, "ai_num_ctx", NUM_CTX))
        self.max_output_tokens = int(getattr(
            self.settings, "ai_max_output_tokens", 384))
        self.keep_alive = str(getattr(
            self.settings, "ai_keep_alive", "30m"))

    def _require_loopback(self):
        if not ollama_url_is_loopback(self.base_url):
            raise AiUnavailable(
                "OLLAMA_BASE_URL is not loopback; refusing to send "
                "plant data off-host")

    # A loopback peer is trusted to be Ollama, not to be well-behaved:
    # cap response size and never follow redirects (a redirect could
    # carry the plant-data payload off-host despite the loopback URL).
    _MAX_RESPONSE_BYTES = 32 * 1024 * 1024

    @staticmethod
    def _opener():
        class _NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args, **kwargs):
                return None  # surfaces as HTTPError -> AiUnavailable
        return urllib.request.build_opener(_NoRedirect)

    def _post(self, path, payload, timeout=None):
        self._require_loopback()
        req = urllib.request.Request(
            self.base_url + path,
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"}, method="POST")
        try:
            with self._opener().open(
                    req, timeout=timeout or self.timeout) as resp:
                raw = resp.read(self._MAX_RESPONSE_BYTES + 1)
            if len(raw) > self._MAX_RESPONSE_BYTES:
                raise AiUnavailable("Ollama response too large")
            out = json.loads(raw.decode() or "{}")
        except AiUnavailable:
            raise
        except Exception as exc:  # URLError/timeout/HTTP/JSON
            raise AiUnavailable(f"Ollama unavailable: {exc}") from exc
        if not isinstance(out, dict):
            raise AiUnavailable("Ollama returned a malformed response")
        return out

    def health(self) -> bool:
        """True only when Ollama answers AND both configured models
        are actually pulled (a running daemon without gemma/bge
        previously reported healthy, then every chat 503'd)."""
        try:
            self._require_loopback()
            req = urllib.request.Request(self.base_url + "/api/tags")
            with self._opener().open(req, timeout=2) as resp:
                if resp.status != 200:
                    return False
                raw = resp.read(1024 * 1024)
            data = json.loads(raw.decode() or "{}")
            names = {str(m.get("name") or m.get("model") or "")
                     for m in data.get("models") or []
                     if isinstance(m, dict)}

            def _present(model):
                # "gemma3" matches pulled "gemma3:latest"/any tag;
                # a tagged request must match that exact tag.
                if model in names:
                    return True
                return ":" not in model and any(
                    n.split(":")[0] == model for n in names)

            return _present(self.chat_model) and \
                _present(self.embed_model)
        except Exception:
            return False

    def _chat_payload(self, messages, stream, max_tokens=None):
        return {
            "model": self.chat_model, "messages": messages,
            "stream": stream, "truncate": False,
            "keep_alive": self.keep_alive,
            # Thinking-capable models (e.g. Gemma 4) think by
            # default when "think" is omitted: the trace burns the
            # num_predict budget + timeout before any content, and
            # it is never shown to the user. Grounded copilot
            # answers must not think.
            "think": False,
            "options": {"temperature": 0.1, "top_p": 0.9,
                        "repeat_penalty": 1.05, "seed": 42,
                        "num_predict": int(max_tokens or
                                           self.max_output_tokens),
                        "num_ctx": self.num_ctx}}

    def chat(self, messages, max_tokens=None) -> str:
        out = self._post("/api/chat", self._chat_payload(
            messages, False, max_tokens))
        if not isinstance(out, dict):
            raise AiUnavailable("Ollama returned a malformed response")
        if out.get("done") is not True:
            raise AiUnavailable("Ollama stream ended before done=true (truncated)")
        if out.get("done_reason") == "length":
            # Truncated mid-answer: citations/verdict may be cut;
            # never present a partial generation as complete.
            raise AiUnavailable(
                "Ollama generation truncated (done_reason=length)")
        message = out.get("message")
        content = message.get("content") if isinstance(
            message, dict) else None
        if not isinstance(content, str) or not content.strip():
            if isinstance(message, dict) and message.get("thinking"):
                raise AiUnavailable(
                    "Ollama model spent its budget thinking and "
                    "returned no answer (think=false not honoured; "
                    "check model/Ollama version)")
            raise AiUnavailable("Ollama returned an empty response")
        return content.strip()[:20000]

    def chat_stream(self, messages, timeout=None, max_tokens=None):
        """Yield raw answer tokens from Ollama /api/chat (stream=True).

        Loopback is enforced eagerly (before any iteration) exactly
        like chat(); tokens are yielded unstripped so callers can run
        them through ai.stream_guard.TagBufferFilter. Hard overall
        deadline (timeout or AI_TIMEOUT_SECONDS): a peer trickling
        tokens forever is cut off, total output is capped like
        chat(), and any connection/HTTP/malformed-line error raises
        AiUnavailable — including mid-stream, after partial tokens,
        so callers must discard partial output on error. An empty
        stream is AiUnavailable, mirroring chat().
        """
        self._require_loopback()
        return self._chat_stream(messages, timeout, max_tokens)

    def _chat_stream(self, messages, timeout=None, max_tokens=None):
        budget = float(timeout or self.timeout)
        deadline = time.monotonic() + budget
        req = urllib.request.Request(
            self.base_url + "/api/chat",
            data=json.dumps(self._chat_payload(
                messages, True, max_tokens)).encode(),
            headers={"Content-Type": "application/json"},
            method="POST")
        total = 0
        yielded = False
        saw_done = False
        try:
            # Socket timeout bounds a single blocked read; the
            # monotonic deadline below bounds the whole stream.
            with self._opener().open(req, timeout=budget) as resp:
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise AiUnavailable(
                            "Ollama stream exceeded hard timeout")
                    # Bound this read by the time left, not the
                    # whole budget: a read starting just before the
                    # deadline must not block a second full budget
                    # (thinking/slow models made total wait ~2x).
                    try:
                        resp.fp.raw._sock.settimeout(remaining)
                    except Exception:
                        pass  # fake/odd transports: deadline check
                        # after the read still applies below
                    line = resp.readline(1024 * 1024 + 1)
                    if time.monotonic() > deadline:
                        raise AiUnavailable(
                            "Ollama stream exceeded hard timeout")
                    if not line:
                        break
                    if len(line) > 1024 * 1024:
                        raise AiUnavailable("Ollama stream line too large")
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        chunk = json.loads(line.decode())
                    except Exception as exc:
                        raise AiUnavailable(
                            "Ollama returned a malformed stream") from exc
                    if not isinstance(chunk, dict) or chunk.get("error"):
                        raise AiUnavailable(
                            "Ollama returned a malformed stream")
                    if chunk.get("done_reason") == "length":
                        raise AiUnavailable(
                            "Ollama generation truncated "
                            "(done_reason=length)")
                    message = chunk.get("message")
                    content = message.get("content") if isinstance(
                        message, dict) else None
                    if chunk.get("done"):
                        saw_done = True
                    if content is None and chunk.get("done"):
                        break
                    if not isinstance(content, str):
                        raise AiUnavailable(
                            "Ollama returned a malformed stream")
                    if not content:
                        if chunk.get("done"):
                            break
                        continue
                    total += len(content)
                    if total > 20000:
                        raise AiUnavailable("Ollama response too large")
                    yielded = True
                    yield content
                    if chunk.get("done"):
                        break
        except AiUnavailable:
            raise
        except Exception as exc:  # URLError/timeout/HTTP
            raise AiUnavailable(f"Ollama unavailable: {exc}") from exc
        if not saw_done:
            raise AiUnavailable("Ollama stream ended before done=true (truncated)")
        if not yielded:
            raise AiUnavailable("Ollama returned an empty response")

    def warmup(self) -> bool:
        """Load chat+embed models before first operator question.
        Best-effort: never raises, core FPA must not depend on it."""
        try:
            self.embed(["warmup"])
            self._post("/api/chat", {
                "model": self.chat_model, "messages": [
                    {"role": "user", "content": "ok"}],
                "stream": False, "think": False,
                "keep_alive": self.keep_alive,
                "options": {"num_predict": 1,
                            "num_ctx": self.num_ctx}}, timeout=120)
            return True
        except Exception:
            return False

    def embed(self, texts) -> list:
        from . import cache as ai_cache
        texts = list(texts)
        cached = [ai_cache.get_embedding(self.embed_model, t)
                  for t in texts]
        missing = [i for i, v in enumerate(cached) if v is None]
        if not missing:
            return cached
        out = self._post("/api/embed", {
            "model": self.embed_model, "keep_alive": self.keep_alive,
            "input": [texts[i] for i in missing]})
        if not isinstance(out, dict):
            raise AiUnavailable("Ollama returned a malformed response")
        vectors = out.get("embeddings")
        if not isinstance(vectors, list) or len(vectors) != len(missing):
            raise AiUnavailable("Ollama embed returned wrong count")
        cleaned, dim = [], None
        for vector in vectors:
            if not isinstance(vector, list) or not vector \
                    or len(vector) > 8192:
                raise AiUnavailable("Ollama embed returned bad vector")
            if dim is None:
                dim = len(vector)
            elif len(vector) != dim:
                raise AiUnavailable(
                    "Ollama embed returned inconsistent dimensions")
            row = []
            for x in vector:
                # bool is an int subclass; NaN/inf would poison the
                # relevance gate (comparisons with NaN are False).
                if isinstance(x, bool) \
                        or not isinstance(x, (int, float)) \
                        or not math.isfinite(x):
                    raise AiUnavailable(
                        "Ollama embed returned non-finite values")
                row.append(float(x))
            cleaned.append(row)
        for idx, row in zip(missing, cleaned):
            cached[idx] = row
            ai_cache.put_embedding(self.embed_model, texts[idx], row)
        return cached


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

    def warmup(self) -> bool:
        return True

    def embed(self, texts) -> list:
        return [_mock_vector(t) for t in texts]

    def chat(self, messages, max_tokens=None) -> str:
        prompt = "\n".join(m.get("content", "") for m in messages)
        # Sources only from inside the retrieved_context fence: a
        # [SRC-n] forged in the user question must never become a
        # mock "source" (chunk text is escaped, so the first real
        # closing fence ends the genuine context).
        fence = re.search(
            r"<retrieved_context>\n(.*?)\n</retrieved_context>",
            prompt, flags=re.S)
        context = fence.group(1) if fence else ""
        sources = re.findall(
            r"\[SRC-(\d+)[^\]]*\]\s*(.*?)(?=\[SRC-\d+|$)",
            context, flags=re.S)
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

    def chat_stream(self, messages, timeout=None, max_tokens=None):
        """Deterministic streaming twin of OllamaClient.chat_stream:
        same interface, yields the mock chat() answer word by word
        (whitespace preserved, [SRC-n] tags stay whole tokens)."""
        text = self.chat(messages)
        return iter(re.findall(r"\S+\s*|\s+", text))


def get_client(settings=None):
    settings = settings or get_settings()
    if getattr(settings, "ai_mock", False):
        return MockOllamaClient(settings)
    return OllamaClient(settings)
