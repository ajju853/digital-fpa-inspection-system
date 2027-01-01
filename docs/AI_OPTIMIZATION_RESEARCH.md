# Digital FPA AI — Industry Research + Optimization (2026-12-31)

Goal: end-to-end working, industry-standard AI copilot on-prem
(no cloud, copilot-only, humans decide). Research covered RAG
quality/evaluation, local LLM serving, production LLMOps/security,
and industrial copilot UX (Microsoft/Salesforce/ServiceNow/Siemens
patterns). This file records what was adopted, what was rejected
and why, and how to tune per hardware.

## Diagnosis (measured, not guessed)

- Live CPU laptop answers: 15–33 s. Generation dominates;
  retrieval was 0.31 s @457 chunks / 1.32 s @2000 chunks
  (tokenize + pure-Python cosine repeated every query).
- Context was up to 6 chunks × 450 words, `num_ctx=8192`,
  `num_predict=768`: prefill + KV cache + output all oversized
  for a grounded short answer on CPU.
- No keep-alive (model unload/reload), no cache, no concurrency
  bound (parallel users thrash CPU), no TTFT/retrieval metrics
  (only total latency), chunking was fixed word windows, chunk
  embeddings carried no title/rev/section context.

## Adopted (implemented on feat/ai-rag-gemma3)

### Serving profile (env-tunable, CPU defaults)
| Var | Default | Why |
|---|---|---|
| `AI_NUM_CTX` | 4096 | Pinned: changing num_ctx reloads Ollama runner; smaller KV = faster prefill |
| `AI_MAX_OUTPUT_TOKENS` | 256 (draft 512, shift 256) | Output tokens are the latency bill on CPU |
| `AI_CONTEXT_MAX_CHARS` | 6000 (chat: max 3 chunks) | Fewer, better chunks; lost-in-the-middle |
| `AI_KEEP_ALIVE` | 30m | No cold reload mid-shift |
| `AI_MAX_CONCURRENT` | 1 | Queue briefly, don't thrash; raise on GPU |
| `AI_QUEUE_TIMEOUT_SECONDS` | 5 | Then honest 429 AI_BUSY |
| `AI_CACHE_TTL_SECONDS` | 1800 | Exact-answer cache (0 disables) |

Plus `think:false`, temperature 0.1, top_p 0.9, repeat_penalty
1.05, seed 42, `POST /ai/admin/warmup` to preload models.

GPU plant profile example: `AI_NUM_CTX=8192
AI_MAX_OUTPUT_TOKENS=768 AI_CONTEXT_MAX_CHARS=16000
AI_MAX_CONCURRENT=4` + Ollama `OLLAMA_NUM_PARALLEL=4
OLLAMA_FLASH_ATTENTION=1 OLLAMA_KEEP_ALIVE=30m`, benchmark first.

### Retrieval quality
- Hybrid BM25 + dense RRF (already) + contextual header field
  weighting (title/rev/section ×2 in BM25; breadcrumb prepended
  to embedded text on reindex — deterministic contextual
  retrieval, no LLM-written context).
- Structure-aware chunking: heading/paragraph/table boundaries,
  ~320-word child chunks, 40-word prose overlap, tables intact.
- Context packing: weak-tail drop, char cap, best first /
  second-best last, max 5 chunks.
- Derived cache (token counters + unit vectors, bounded 4096):
  warm retrieval 0.31→0.03 s @457, 1.32→0.13 s @2000 (measured).
- Column projection instead of ORM entities per query.
- Query-embedding LRU cache; exact-answer cache keyed by user
  (never cross-user), context, language, model, prompt version
  and corpus fingerprint (index change = automatic miss).
  Semantic answer cache deliberately rejected: a paraphrase can
  change machine/part/revision meaning.

### LLMOps / observability
- `ai_interactions` now stores TTFT, retrieval ms, retrieved
  count, cache hit, prompt version (migration `d6e7f8a9b0c1`);
  still no raw query/answer.
- Admin status: latency/TTFT p50+p95, retrieval p95, cache hit
  rate, feedback up/down, serving profile, cache stats.
- Prompt versioning (`PROMPT_VERSION`) for attribution + cache
  invalidation.
- Eval runner: Recall@5/10 + MRR when gold labels present,
  per-language slices, existing citation/refusal/RBAC gates.

### Mobile sheet v2 duplicate guard
- One active sheet at a time (Home banner vs checklist pill).
- Identical in-flight question shares one generation.
- Duplicate interaction / consecutive identical bubble appends once.

## Rejected / deferred (evidence-based)
- GraphRAG, agentic/corrective loops, HyDE/multi-query by
  default: cost/latency/hallucination risk on CPU small model;
  deterministic routing + hybrid retrieval wins here.
- Semantic chunking, ColBERT, new vector DB: complexity without
  measured need; pgvector path already stubbed for scale.
- Cross-encoder reranker always-on: precision win but CPU cost
  (~seconds/query); stays opt-in flag, benchmark p95 first.
- Fine-tuning first: unmeasurable without golden set growth.
- Cloud anything: breaks on-prem premise.

## SLOs to verify on Ajju's laptop (real gemma4:e2b + bge-m3)
- TTFT p50/p95, total p95, retrieval p95 from admin status.
- Golden eval live per role: RBAC leaks 0, superseded 0,
  injection 0, citation ≥0.95, refusal ≥0.90, false-refusal ≤0.10.
- Add gold_titles/gold_doc_ids to golden cases → Recall@10/MRR
  baseline before any further tuning.
- Reindex after this change (contextual embeddings + new
  chunking), then re-run eval; compare, don't assume.

## Sources (selected)
- Anthropic contextual retrieval results (failure −35/−49/−67%
  ladder): https://dataaspirant.com/blog/contextual-retrieval/
- Hybrid BM25+dense RRF practice:
  https://www.techardentlabs.com/insights/how-to-make-rag-efficient
- RAG evaluation separation (retrieval vs generation):
  https://codebuilders.tech/guides/evaluate-rag-pipeline-production
- Ollama keep-alive/context/parallel tuning:
  https://howtocodepage.com/learn/ollama/ollama-performance-tuning/
- LLM latency metrics TTFT/TPOT, OTel GenAI conventions:
  https://clickhouse.com/resources/engineering/llm-inference-latency
- BGE-M3 multilingual: https://huggingface.co/BAAI/bge-m3

## Perceived-instant update (2027-01-01)

Operator ask: "1 sec jawab chahiye". Honest physics: CPU generation
of a grounded answer is 15-33 s and no prompt trick changes that;
what CAN be ~1 s is the first useful, verified content. Adopted:

- **Deterministic fast path** (`AI_FAST_PATH=1`, `ai/fastpath.py`):
  greeting, inspection list/details/count (role-scoped SQL), and
  record lookups by explicit code (gauge/NCR/FPA id -> verbatim
  extractive evidence with citations) bypass embedding+generation
  entirely — measured <1 s end to end. Synthesis/how/why/compare
  and SOP-steps keep the LLM path. Inspector = own inspections
  only; store receiver gets no inspection list.
- **Evidence-first streaming**: `/ai/chat` emits a verified
  `sources` SSE event after retrieval, before generation; mobile
  now truly streams (XHR onprogress — RN fetch buffered the whole
  SSE body, so sources/tokens never rendered until done) and shows
  source cards while drafting. Web already folded citations live.
- **Generation diet**: chat 256 output tokens, 6000 context chars,
  max 3 chunks, prompt capped at 120 words / direct-answer-first.
- **Warmup on open**: health probe (sheet/drawer open) preloads
  chat+embed models in background, throttled 10 min — first
  question pays no cold load.
- Exact-answer cache TTL 300 -> 1800 s (corpus fingerprint still
  invalidates instantly on any index change).

Still true: a novel synthesis question on CPU takes seconds to
draft; sources land in ~1 s and tokens stream. Sub-second full
generation needs GPU serving (profile above) or a smaller model.
