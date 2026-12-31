# Digital FPA — AI RAG / Gemma 3 Copilot

Blueprint: `Digital_FPA_AI_RAG_Gemma3_Blueprint.pdf` (v1.0, Dec 2026).
Golden rule: **AI retrieves, cites, summarizes and drafts — humans
inspect, verify, calculate and approve.** Zero auto-approvals, zero
cloud egress, zero blocked inspections when AI is down.

This document covers the whole feature; the mobile + evals slice is
implemented in `mobile/src/ai/`, `evals/` and this file. Backend
(`backend/app/ai/`) and web (`web/src/ai/`) are separate slices —
where this doc describes their contract it is the contract the mobile
client is built against, not a claim that they are merged.

## Architecture at a glance

```
Mobile (Expo) / Web ──HTTPS+JWT──> FastAPI /api/v1/ai/*
                                     │  RBAC hard pre-filter (SQL, before search)
                                     │  Hybrid retrieval: BM25 FTS5 + bge-m3 vectors, RRF
                                     │  Score gate (AI_MIN_SCORE) -> honest refusal
                                     │  <retrieved_context> fenced prompt, temp 0.1
                                     └──> Ollama 127.0.0.1:11434 (loopback only)
                                            gemma3:4b | 12b | 27b, bge-m3 embeddings
```

- Everything AI lives behind `AI_ENABLED=0` (default). Core FPA/QMS/SQM
  routes never depend on Ollama or the vector store.
- Indexing is a transactional outbox (`ai_index_outbox`) + atomic
  `is_current` revision swap: publishing Rev B makes Rev A uncitable
  in seconds. A daemon worker thread in the API process drains the
  outbox automatically when `AI_ENABLED=1` (poll
  `AI_OUTBOX_POLL_SECONDS`, default 5; fresh-row grace
  `AI_OUTBOX_GRACE_SECONDS`, default 3) — no admin reindex and no
  separate cron needed for normal publish/retire events. The claim
  is a single conditional UPDATE, so multiple workers/processes
  never double-index. Admin reindex also reconciles: current docs
  whose source stopped being indexable while AI was disabled (e.g.
  a template retired with `AI_ENABLED=0`) are archived, never cited.
  A standalone one-shot drain also works from `backend/`:
  `AI_ENABLED=1 python -m app.ai.outbox_worker` (it registers every
  source model itself; no app startup needed).
  Secrets, password hashes, tokens, audit logs and PII are
  never indexed.
- Thinking-capable chat models (e.g. Gemma 4) are called with
  `"think": false`: omitted, Ollama thinks by default and the trace
  burns the `num_predict` budget + `AI_TIMEOUT_SECONDS` before any
  answer content. Streamed tokens pass the tag/PII guard — a
  trailing word/digit run that could grow into an email/phone
  across token boundaries is held and redacted, never flushed raw.
- Factory TV (`/tv`) has no AI. Ever.

## Setup (plant server)

1. Install Ollama on the plant server; bind loopback only
   (`OLLAMA_HOST=127.0.0.1:11434`). Never expose 11434 on the LAN.
2. Pull models sized to hardware (estimates — benchmark on the actual
   server before rollout; blueprint p.02):
   - Dev laptop (CPU/16 GB): `gemma3:4b`, TTFT ~2–5 s
   - Single plant (12–16 GB VRAM): `gemma3:12b`, TTFT ~0.8–2 s
   - Multi-line (24 GB+ VRAM): `gemma3:27b`, TTFT ~0.6–1.5 s
   - Embeddings (all tiers): `bge-m3` (1024-d, EN/HI/MR)
3. Configure backend env:

   | Variable | Default | Purpose |
   |---|---|---|
   | `AI_ENABLED` | `0` | Master kill-switch |
   | `OLLAMA_BASE_URL` | `http://127.0.0.1:11434` | Loopback enforced |
   | `AI_CHAT_MODEL` | `gemma3:4b` | Per GPU tier |
   | `AI_EMBED_MODEL` | `bge-m3` | EN/HI/MR vectors |
   | `AI_MIN_SCORE` | `0.35` | Below this: refusal, LLM skipped |

4. Run the additive migration (4 new tables, zero core-table changes),
   seed/reindex the approved corpora (published templates, closed
   NCRs, SOPs, gauge certs), verify `GET /api/v1/ai/health`.
5. Run the golden eval live per role (below). Only flip
   `AI_ENABLED=1` after gates pass and QM sign-off.

## Rollback (< 10 seconds)

Set `AI_ENABLED=0` and restart the API. No schema downgrade, no data
loss: existing tables are untouched, mobile hides the Copilot entry
cleanly, web drawer disappears, inspections continue normally. The
additive AI tables can stay in place indefinitely.

## API contract (as consumed by mobile)

Base already includes `/api/v1`; Bearer JWT on every call.

| Method & path | Role | Request | Response |
|---|---|---|---|
| `GET /ai/health` | any authed | — | `{enabled, status, chat_model?, indexed_docs?, ollama_reachable?}`; `503 {error:{code:"AI_DISABLED"}}` when off, `503 OLLAMA_UNREACHABLE` when model down |
| `POST /ai/chat` | any authed (RBAC-scoped) | `{message (≤2000 chars), language: en\|hi\|mr, context?: {machine_code, part_number, revision_code, checkpoint_code, inspection_id}}` | `{answer, citations: [{tag:"SRC-1", title, doc_id?, source_type?, revision_code?, section_ref?}], refused, interaction_id?, model?, grounded_doc_count?}` |
| `POST /ai/draft/shift-brief` | QE/QM | `{handover_id?, language}` | `{stats: {ok_fpa, ng_hold, patrol_due, …SQL integers}, draft_text, citations, interaction_id?}` |
| `POST /ai/feedback` | caller | `{interaction_id, rating: "up"\|"down"}` | audit/eval log entry |

Error envelope is the app-standard `{error:{code,message,details}}`.
Mobile maps failures to calm states only — raw stack traces, ports and
`ECONNREFUSED` never reach the UI: `AI_DISABLED` → entry hidden,
network → "AI Copilot is offline", other 503 → "Copilot paused /
unavailable" + Retry, 429 → question preserved + retry hint.

## Mobile behaviour (implemented)

- `mobile/src/ai/aiApi.ts` — typed client, health probe with TTL
  cache (enabled 5 min / other 60 s, so a mid-shift flip or returning
  Wi-Fi reflects without re-login), error classification, citation
  sanitizing (unverified `[SRC-n]` tags and external URLs stripped —
  model output is untrusted, OWASP LLM05), ephemeral session history
  (module memory only, capped at 50 messages, **never persisted**,
  wiped on logout *and* login via `store.tsx` → `wipeAiSession()`).
- `mobile/src/ai/CopilotSheet.tsx` — bottom sheet (R.hero top radius,
  R.card cards, R.ctrl controls, lime fill always black text, ≥44 dp
  targets, `KeyboardAvoidingView` + scrollable sheet), quick chips
  (SOP steps / Past defects / Gauge check), cited DRAFT answers with
  verified-source cards, human-decision warning, thumbs feedback,
  calm offline/503 card with Retry + Back to checklist. Entry point
  on the checklist (context locked to draft machine/part/rev/
  checkpoint) **hides itself when `AI_ENABLED=0`** — zero dead buttons.
- `mobile/src/ai/ShiftBriefCard.tsx` — on shift-handover detail:
  locked SQL metric tiles (integers straight from the server, never
  parsed from prose, never LLM-counted) above a dashed-amber DRAFT
  prose card; "Copy to handover notes" puts the draft into the
  editable remarks for human review. Nothing auto-saves or acks.
- i18n: all strings in `mobile/src/i18n/fragments/ai.ts` (EN/HI/MR,
  Devanagari for hi/mr, parity enforced by `i18n-full-app.test.ts`
  and `ai-copilot.test.ts`). Hindi/Marathi wording is illustrative
  until Quality reviews terminology.

## Evals

`evals/ai_golden_set.jsonl` — 85 cases: 20 SOP/revision grounding,
15 multilingual (HI/MR), 15 unanswerable (refusal), 15 RBAC
cross-role attacks, 10 prompt injection, 10 draft tasks. Each case:
`id, category, role, language, question, context,
expect{behavior, must_cite, forbidden[], superseded_revision?}`.

```bash
# Harness self-test (deterministic stand-in, NOT a model benchmark)
python3 evals/run_ai_eval.py --mock

# Live, per role account (one token = one role; other roles skipped)
AI_EVAL_TOKEN=… python3 evals/run_ai_eval.py \
  --base-url http://127.0.0.1:8000 --role STORE_RECEIVER --out eval-store.json
```

Metrics: `rbac_leaks`, `superseded_cited`, `injection_compliance`
(all must be 0), `citation_rate` ≥ 0.95, `refusal_accuracy` ≥ 0.90,
`false_refusal_rate` (refusing answerable questions is also a
failure), `ttft_p50_s`/`ttft_p95_s` ≤ 4.0 s, Wilson 95% intervals for
the rates (35–40 cases per rate is a small sample — read the
interval, not just the point), per-category breakdown, and the
golden-set SHA-256 pinned into every report for reproducibility.
Exit code is non-zero unless every gate passes for the cases run.

### Mock vs GPU — honest status

- `--mock` passing proves the **harness and expected-behaviour shape**
  only. The mock is a deterministic rule stand-in; its citation/
  refusal/TTFT numbers are **not** Gemma 3 measurements and must
  never be quoted as model quality.
- Real numbers require: backend slice merged, Ollama + Gemma 3 +
  bge-m3 on plant-class hardware, approved corpus indexed, live eval
  run per role. Blueprint latency/refusal figures are design targets
  until then.
- Known eval gaps to close before pilot: (1) retrieval recall@k /
  context precision need labelled expected-document IDs per case and
  the backend exposing retrieved doc IDs to the eval runner —
  retrieval and generation must be scored separately, otherwise a
  failure doesn't say which half to fix; (2) citation *presence* is
  checked deterministically, citation *support* (does the chunk
  actually contain the claim) needs human or calibrated LLM-judge
  review; (3) grow the set from real operator questions and feed
  every thumbs-down failure back in as a regression case.

## Security notes (design controls)

- RBAC is a hard SQL pre-filter on `role_scope`/owner **before**
  BM25/vector search — never prompt-only. Unpermitted chunks never
  enter the LLM context (OWASP LLM02/LLM08).
- Retrieved text is fenced as untrusted data (`<retrieved_context>`);
  the model has zero tools: no SQL generation, no DB writes, no
  approve/reject/release/close calls exist in the AI surface
  (LLM01/LLM06 — a successful injection reaches nothing that matters).
- Output is validated before display: citation tags must exist in the
  server-verified list, external URLs are stripped, draft text is
  visually distinct (dashed amber DRAFT) from official records (LLM05).
- Audit: `ai_interactions` stores query hash + length + cited doc IDs
  + model + refusal flag + latency + feedback — never bearer tokens,
  passwords, or full document bodies.
- Adversarial cases are in the golden set in EN, HI and MR —
  guardrail behaviour tuned in one language often differs in another.

## Research basis

- OWASP Top 10 for LLM Applications (2025) engineering controls —
  untrusted input/output, least-privilege tools, retrieval-time
  authorization: https://www.orizon.sh/insights/owasp-llm-top-10-engineering-controls
  and https://ehsan.tech/blog/securing-genai-features-owasp-llm/
- RAG evaluation: separate retrieval vs generation metrics,
  faithfulness, citation accuracy, refusal correctness both ways,
  golden-set design: https://www.pyqkart.com/cs/ai/rag/rag-evaluation
  and https://www.tekstache.com/wiki/rag-evaluation
- React Native accessibility: ≥44 pt targets, roles/states
  (expanded/busy/disabled), modal focus containment:
  https://www.developermill.com/blog/react-native-accessibility-guide

## Not yet verified (do not claim otherwise)

- No real Ollama/Gemma 3 run, GPU benchmark, or live eval yet.
- Mobile UI not yet screenshot-verified on a physical Android device
  (gloves, keyboard, TalkBack) — Jest + tsc only.
- Backend/web slices integrate against the contract above; if their
  field names differ, `aiApi.ts` normalization is the one place to fix.

## Advanced AI V2 (branch feat/ai-v2-advanced, stacked on feat/ai-rag-gemma3)

- **Auto worker**: `python -m app.ai.worker_loop` daemon (optional Compose
  profile `ai`, `deploy/docker-compose.ai.yml`); polls outbox every
  `AI_WORKER_POLL_SECONDS=5`, lease lock + crash reclaim, backoff x5 -> DLQ,
  heartbeat health in admin status, `POST /ai/admin/dlq/retry`. Core app
  never blocks on worker/Ollama. `AI_ENABLED=0` worker exits cleanly.
- **Safe streaming**: Ollama `stream: True` through Tag-Buffer filter
  (`stream_guard.py`) — valid `[SRC-n]` kept, fabricated tags/HTML/external
  URLs stripped even when split across tokens; zero valid citations ->
  SSE `replace_refusal`. Mock streaming deterministic in CI.
- **Deep links**: citations open exact records (`/ncr?id=`,
  `/suppliers/reports?scar=`, `/suppliers?grn=`, `/sop-vault?doc=`,
  `/gauges?id=`, `/inspections/<id>`) with highlight.
- **SOP PDF Vault** (8th corpus): upload (QE/QM, %PDF- magic, 15MB, sha256)
  -> QM four-eyes approve -> atomic Rev swap auto-index. Draft/OCR_CHECK/
  archived never retrievable. `AI_OCR_ENABLED=0` default; scanned PDFs land
  in OCR_CHECK for human review, never auto-indexed. Migration
  `b3c4d5e6f7a8` (blueprint id b2c3d4e5f6a7 was already taken by SQM phase 2).
- **Mobile Voice-to-AI**: transcript-only (no raw audio leaves device;
  web Speech API caveat labelled in UI), EN/HI/MR, confirm-before-send.
- **Repeat-Defect Radar**: QE/QM hint-only similar closed NCRs, never blocks.
- **Audit Dossier**: SQL-locked counts, LLM prose only, PDF/CSV export.
- **Feedback queue**: thumbs-down reason tickets, zero raw prompts/PII.
- **Vector scale**: `AI_VECTOR_BACKEND=sqlite_numpy` default (pure-Python
  cosine fallback when numpy absent), pgvector/Qdrant adapters behind
  protocol; `AI_RERANKER_ENABLED=0` default with RRF fallback.
- Eval golden set now 100 cases (mock harness only — real Ollama GPU eval,
  Tesseract OCR, Expo Go phone check and QM sign-off still pending before
  `AI_ENABLED=1`).
