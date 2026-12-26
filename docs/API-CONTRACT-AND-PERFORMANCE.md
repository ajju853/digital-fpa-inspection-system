# Digital FPA Inspection Management System — API Contract Checking & Performance Design

> **Status:** Proposed (pending Ajju approval) · **Date:** 2026-12-26
> **Companion:** `docs/RESEARCH-AND-ADR.md` (ADR-009 auth, ADR-010 ORM, ADR-016 testing, ADR-017 CI)
> **Principle:** Mobile (Expo) and web (React) clients are built against a **frozen, machine-checked contract**. If a backend change breaks the shape, status code, or error format any client depends on, **CI fails before merge** — not in the plant, not on an inspector's phone.

---

## 1. The contract, defined

### 1.1 Single source of truth
- FastAPI **Pydantic v2 response models** (`response_model=...`) on **every** endpoint — no endpoint returns a raw dict. Request models likewise; `extra="forbid"` on request models so typos fail loudly.
- FastAPI generates **OpenAPI** from those models. The committed `contracts/openapi.snapshot.json` is the frozen contract (see §4).
- TypeScript client types are **generated** from the OpenAPI snapshot (e.g. `openapi-typescript` — verify at install) into mobile + web; hand-written duplicate types are forbidden. A type regeneration diff in CI = contract change = review required.

### 1.2 Standard response envelopes
Success (single resource) — resource returned directly, no wrapper, so generated types stay clean; list endpoints use a fixed envelope:

```json
// GET /api/v1/inspections/{id}  → 200
{ "id": "uuid", "machine_id": "uuid", "status": "APPROVED",
  "computed_status": "PASS", "checkpoint_results": [ ... ],
  "created_at": "2026-12-26T10:15:00Z", "version": 3 }

// GET /api/v1/inspections?page=1&page_size=50 → 200
{ "items": [ ... ], "page": 1, "page_size": 50, "total": 1234 }
```

Error — **one format for every error, every endpoint** (custom exception handlers; FastAPI's default 422 shape is remapped):

```json
{ "error": {
    "code": "INSPECTION_ALREADY_APPROVED",
    "message": "Inspection is already approved and cannot be modified.",
    "details": { "inspection_id": "uuid" },
    "request_id": "01J...ULID/uuid"
} }
```
- `code`: stable machine-readable SCREAMING_SNAKE enum (clients switch on this, never on `message`).
- `message`: human-readable, safe to show; no stack traces, SQL, or internal paths.
- `details`: optional structured context (field errors for 422: `details.fields: [{field, issue}]`).
- `request_id`: echoed in `X-Request-ID` header, present in server logs + audit log.

### 1.3 Status-code contract
| Code | Meaning here |
|------|--------------|
| 200 | Read / update / action succeeded |
| 201 | Created (inspection, user, machine…) + `Location` header |
| 202 | Accepted async job (report generation) + job resource |
| 204 | Deleted / no-content action (rare — soft-delete preferred for audit) |
| 400 | Malformed request / business-rule violation with `error.code` |
| 401 | Missing/expired/invalid token |
| 403 | Authenticated but role/permission denied |
| 404 | Not found **or** not visible to this role (don't leak existence) |
| 409 | Conflict: duplicate idempotency key with different payload, version mismatch (optimistic locking), illegal state transition |
| 413 / 415 | Photo too large / unsupported media type |
| 422 | Validation failed (field-level `details.fields`) |
| 429 | Rate limited (login, upload) + `Retry-After` |
| 500 | Unexpected — generic `INTERNAL_ERROR`, details only in logs |

### 1.4 Field/type rules
- IDs: UUID strings. Timestamps: ISO-8601 UTC (`...Z`); clients render IST. Dates: `YYYY-MM-DD`.
- Enums: closed sets documented in OpenAPI (`status`, `computed_status`, roles, checkpoint result). Adding an enum value = contract change (clients must handle unknown values gracefully — render raw, never crash).
- Nullable vs absent: fields are **always present**, `null` when empty — never sometimes-missing.
- Numbers: measurements as JSON numbers with unit field separate (`value`, `unit`); money/precision values as strings if exactness matters (not expected in FPA v1).
- Pagination: `page/page_size` (max 200) or cursor for audit log; sorting via allow-listed `sort` param only.

---

## 2. Contract test system design

### 2.1 Layers (all run in CI on every PR)
1. **Schema validation tests** — every endpoint exercised via `httpx.AsyncClient` against the real app + real PostgreSQL (Compose/Testcontainers); response validated against its Pydantic response model **and** the committed JSON Schema derived from OpenAPI. Catches field renames, type changes, missing fields, wrong status codes.
2. **Golden/snapshot tests** — normalised response bodies (UUIDs/timestamps/`request_id` scrubbed) compared to committed snapshots (`syrupy` or plain JSON files — verify at install). Catches accidental shape drift that schema validation alone allows (e.g. a field silently becoming `null`).
3. **OpenAPI snapshot diff** — generated OpenAPI compared to `contracts/openapi.snapshot.json` (§4). Catches contract changes even for endpoints a test forgot to call.
4. **Coverage-of-contract meta-test** — a test that introspects `app.routes` and **fails if any route lacks**: `response_model`, documented error responses, an auth dependency (or explicit public allow-list entry), and at least one contract test case registered in the matrix (§2.3). New endpoint without contract tests = red CI by construction.
5. **Schemathesis fuzzing** (nightly/scheduled, not per-PR initially) — property-based calls generated from OpenAPI to find 500s on edge inputs. Source: [API testing tools 2026](https://www.peepsai.com/guides/api-testing-tools).

### 2.2 File layout
```
backend/
  app/ ...                      # FastAPI app, Pydantic schemas = contract source
  contracts/
    openapi.snapshot.json       # frozen contract (committed, reviewed in PRs)
    schemas/                    # generated JSON Schemas per response model (optional)
  tests/
    conftest.py                 # app, AsyncClient, DB, user/role factories, auth headers
    contract/
      conftest.py               # schema loader, snapshot scrubber, assert_contract()
      matrix.py                 # ENDPOINT_MATRIX: every route → cases (see 2.3)
      test_contract_matrix.py   # parametrized runner over the matrix
      test_openapi_snapshot.py  # §4 diff
      test_route_coverage.py    # meta-test: no undocumented/unauthed route
      test_error_contract.py    # error envelope for 400/401/403/404/409/422/429
      test_auth_contract.py     # §5 negative/auth cases
      snapshots/                # golden JSON per case (scrubbed)
    unit/                       # status-calculation rules, barcode validation…
    integration/                # DB, jobs, storage, report generation
  perf/
    k6/                         # load scenarios (§7)
    README.md                   # how to run, budgets, last evidence link
```

### 2.3 Endpoint matrix (the registry that makes coverage enforceable)
```python
# tests/contract/matrix.py
from dataclasses import dataclass

@dataclass(frozen=True)
class Case:
    name: str                 # unique, used for snapshot filename
    method: str
    path: str                 # concrete path with seeded IDs filled by fixture
    role: str | None          # None = unauthenticated case
    expect_status: int
    expect_model: str | None  # Pydantic model name for schema validation
    payload: dict | None = None

ENDPOINT_MATRIX: list[Case] = [
    Case("login_ok",            "POST", "/api/v1/auth/login", None,        200, "TokenPair", {...}),
    Case("login_bad_password",  "POST", "/api/v1/auth/login", None,        401, "ErrorEnvelope", {...}),
    Case("me_inspector",        "GET",  "/api/v1/auth/me",    "INSPECTOR", 200, "UserOut"),
    Case("inspections_list",    "GET",  "/api/v1/inspections","INSPECTOR", 200, "InspectionPage"),
    Case("inspection_create",   "POST", "/api/v1/inspections","INSPECTOR", 201, "InspectionOut", {...}),
    Case("inspection_approve",  "POST", "/api/v1/inspections/{id}/approve", "SUPERVISOR", 200, "InspectionOut"),
    Case("inspection_approve_forbidden", "POST", "/api/v1/inspections/{id}/approve", "OPERATOR", 403, "ErrorEnvelope"),
    # … one happy + key negative case per route, all 4 roles where relevant
]
```

### 2.4 Example contract test code
```python
# tests/contract/conftest.py
import re, uuid
import pytest
from jsonschema import Draft202012Validator

SCRUB = [(re.compile(r"[0-9a-f]{8}-[0-9a-f-]{27,}"), "<uuid>"),
         (re.compile(r"\d{4}-\d{2}-\d{2}T[\d:.]+Z"), "<ts>")]

def scrub(obj):
    if isinstance(obj, dict):  return {k: scrub(v) for k, v in obj.items()
                                       if k not in {"request_id"}}
    if isinstance(obj, list):  return [scrub(v) for v in obj]
    if isinstance(obj, str):
        for pat, rep in SCRUB: obj = pat.sub(rep, obj)
    return obj

def assert_contract(resp, *, status: int, schema: dict) -> dict:
    assert resp.status_code == status, resp.text
    assert resp.headers["content-type"].startswith("application/json")
    assert "x-request-id" in resp.headers
    body = resp.json()
    errors = sorted(Draft202012Validator(schema).iter_errors(body),
                    key=lambda e: e.json_path)
    assert not errors, "\n".join(f"{e.json_path}: {e.message}" for e in errors)
    return body
```
```python
# tests/contract/test_contract_matrix.py
import json, pathlib
import pytest
from .matrix import ENDPOINT_MATRIX
from .conftest import assert_contract, scrub

SNAP = pathlib.Path(__file__).parent / "snapshots"

@pytest.mark.parametrize("case", ENDPOINT_MATRIX, ids=lambda c: c.name)
async def test_contract(case, client, auth_headers, seeded, openapi_schemas, update_snapshots):
    headers = auth_headers(case.role) if case.role else {}
    path = case.path.format(**seeded)               # seeded IDs from fixtures
    resp = await client.request(case.method, path, json=case.payload, headers=headers)
    body = assert_contract(resp, status=case.expect_status,
                           schema=openapi_schemas[case.expect_model])
    golden = SNAP / f"{case.name}.json"
    if update_snapshots:                            # explicit --update-snapshots flag only
        golden.write_text(json.dumps(scrub(body), indent=2, sort_keys=True))
    assert scrub(body) == json.loads(golden.read_text()), \
        f"Contract drift in {case.name}. If intended: regenerate snapshot + " \
        f"openapi.snapshot.json, update clients, and call it out in the PR."
```
```python
# tests/contract/test_route_coverage.py  (meta-test)
PUBLIC = {("POST", "/api/v1/auth/login"), ("POST", "/api/v1/auth/refresh"),
          ("GET", "/health"), ("GET", "/api/v1/openapi.json")}

def test_every_route_is_contracted(app):
    from .matrix import ENDPOINT_MATRIX
    covered = {(c.method, normalise(c.path)) for c in ENDPOINT_MATRIX}
    problems = []
    for route in app.routes:
        for method in route.methods - {"HEAD", "OPTIONS"}:
            key = (method, route.path)
            if key in PUBLIC: continue
            if getattr(route, "response_model", None) is None:
                problems.append(f"{key}: missing response_model")
            if not route.dependencies and not has_auth_dependency(route):
                problems.append(f"{key}: missing auth dependency")
            if key not in covered:
                problems.append(f"{key}: no contract case in matrix.py")
    assert not problems, "\n".join(problems)
```

### 2.5 How CI fails on contract break (GitHub Actions)
```yaml
# .github/workflows/ci.yml (excerpt)
jobs:
  backend-contract:
    runs-on: ubuntu-latest
    services: { postgres: { image: postgres:16, env: {...}, ports: ["5432:5432"] } } # verify version at install
    steps:
      - uses: actions/checkout@v4            # verify action versions at install
      - run: pip install -e backend[test]    # or uv sync — one tool, pinned
      - run: alembic -c backend/alembic.ini upgrade head
      - run: pytest backend/tests/contract backend/tests/unit -q
      - run: python backend/scripts/check_openapi_snapshot.py   # §4, exit 1 on diff
      - run: python backend/scripts/check_client_types.py       # regen TS types, git diff --exit-code
```
Failure modes that turn CI red: renamed/removed field, type change, new required field, status-code change, error-envelope change, undocumented new route, route without auth, OpenAPI drift, stale generated TS types. **Updating a snapshot is a deliberate, reviewed act**: PR must state "contract change", list affected clients, and land client updates in the same PR (monorepo) or a versioned API bump (`/api/v2`) if old mobile builds must keep working — mobile apps in the plant update slowly, so **additive-only changes within `/api/v1`** is the default rule.

---

## 3. Negative / auth contract cases (minimum set)
For **every** protected endpoint class, matrix cases must include:
- No token → 401 `UNAUTHENTICATED`; expired token → 401 `TOKEN_EXPIRED`; tampered signature → 401; refresh token used as access token → 401.
- Each of the 4 roles against endpoints they must **not** access → 403 `FORBIDDEN` (role matrix table in test data, generated cases).
- Wrong-password login → 401 with generic message (no user-existence leak); disabled user → 401/403 per spec; login rate-limit → 429.
- Validation: missing required field, wrong type, unknown extra field, out-of-range numeric checkpoint, invalid enum, malformed barcode → 422 with `details.fields`.
- State machine: approve already-approved → 409; edit approved inspection → 409; submit with incomplete checkpoints → 422/409 per spec; duplicate idempotency key same payload → original 201 replayed; same key different payload → 409.
- Not-found / cross-plant or other-user resource → 404 (no existence leak).
- Upload: oversize photo → 413; non-image → 415; photo for non-existent inspection → 404.
- Pagination abuse: `page_size=10000` → clamped or 422 per spec (pick one, test it).

---

## 4. OpenAPI snapshot diff approach
1. `scripts/dump_openapi.py` writes `app.openapi()` with sorted keys, stable ordering, examples scrubbed → `contracts/openapi.snapshot.json`.
2. CI regenerates to a temp file and diffs; any diff = failure with the diff printed in the job log.
3. Intentional change flow: developer regenerates snapshot + TS types locally, commits both, PR template checkbox: *"Contract change? Clients updated? Backward-compatible with deployed mobile build?"*
4. Breaking-change heuristic (optional, later): `oasdiff` or similar (verify at install) to classify breaking vs additive in the PR comment. Snapshot diff alone is sufficient for v1.

---

## 5. Performance budgets (p95, server-side, plant-scale load)
Budgets are **targets to verify by measurement** (§8), not claims. Measured on the deployment-class machine, warm, excluding client network.

| Endpoint class | Examples | p50 | p95 | p99 |
|---|---|---|---|---|
| Health / auth me | `GET /health`, `GET /auth/me` | 20ms | 50ms | 100ms |
| Login (Argon2id verify dominates) | `POST /auth/login` | 150ms | 300ms | 500ms |
| Master-data reads (cached client-side) | machines (41), checkpoints (20) | 30ms | 80ms | 150ms |
| List/register (paginated, filtered) | `GET /inspections` | 80ms | 200ms | 400ms |
| Detail read (20 checkpoints + photos meta) | `GET /inspections/{id}` | 80ms | 200ms | 400ms |
| Create/submit inspection (no photos) | `POST /inspections`, `/submit` | 120ms | 300ms | 600ms |
| Approve/reject action | `POST /inspections/{id}/approve` | 80ms | 200ms | 400ms |
| Photo upload (≤500KB compressed) | `POST /inspections/{id}/photos` | 300ms | 800ms | 1.5s (excl. client uplink) |
| Dashboard aggregation | `GET /dashboard/summary`, trends, pareto | 150ms | 400ms | 800ms |
| Report request (async) | `POST /reports` → 202 | 50ms | 100ms | 200ms |
| Report generation (background) | PDF / Excel | — | ≤10s PDF, ≤15s Excel (≤5k rows) | — |
| Notifications list | `GET /notifications` | 50ms | 120ms | 250ms |

Mobile budgets: cold start to interactive ≤2.5s on reference device; scan-to-recognised ≤1s typical label; draft save (SQLite) ≤100ms; offline queue drains without UI jank. Web: dashboard first meaningful paint ≤2s on plant LAN.

---

## 6. Database indexes & query patterns
| Table | Index / pattern | Serves |
|---|---|---|
| `inspections` | `(machine_id, created_at DESC)`, `(status, created_at DESC)`, `(inspector_id, created_at DESC)`, `(batch_code)`, unique `(client_uuid)` idempotency | register filters, machine history, sync dedupe |
| `checkpoint_results` | `(inspection_id)`, `(checkpoint_id, result, created_at)` via join/materialised date | detail load, failure pareto |
| `photos` | `(inspection_id)`, unique `(client_uuid)`, `(sha256)` | evidence list, dedupe/integrity |
| `audit_log` | `(entity_type, entity_id, created_at)`, `(actor_id, created_at)`, `(created_at)`; append-only, consider monthly partitions after year 1 | audit queries, retention |
| `notifications` | `(user_id, read_at, created_at DESC)` | in-app centre, unread count |
| `refresh_tokens` | unique `(token_hash)`, `(user_id, revoked_at)` | auth |
| `users` | unique `(username/email)` (case-insensitive), `(role, is_active)` | login, admin |
| `machines`/`checkpoints` | unique `(code)`, `(is_active, sort_order)` | master data |
| Barcodes | `(barcode_value)` on inspection barcode slots / dedicated table | traceability lookup |

Rules: every list endpoint has a matching index for its filter+sort; `EXPLAIN ANALYZE` evidence for register + dashboard queries at seed scale (≥100k inspections simulated); no `SELECT *` in list views; keyset pagination for audit log; dashboard aggregations computed in SQL (`GROUP BY` on indexed columns), never by loading rows into Python; cache master data + dashboard summary (short TTL, invalidated on write) only after measuring need.

### N+1 prevention checks
- Repository functions declare eager loading explicitly (`selectinload` for checkpoint_results/photos, `joinedload` for machine/inspector).
- **Query-count test**: contract/integration test wraps list + detail endpoints with a SQLAlchemy event listener counting statements; assert ≤ fixed budget (e.g. list ≤4 queries regardless of page size 10 vs 50). A new N+1 fails CI.
- `lazy="raise"` (or async equivalent discipline) on relationships in hot paths so accidental lazy loads error in tests instead of silently querying.
- Slow-query log threshold in staging (e.g. >200ms) reviewed per phase.

---

## 7. Load test plan
- **Tool:** **k6** primary (JS/TS scripts, built-in thresholds that fail CI with non-zero exit, arrival-rate executors) — Locust acceptable alternative if team prefers Python scenarios. k6 2.4.0 / Locust 2.48.0 were the versions in Dec-2026 comparisons — **verify at install**. Sources: [Locust vs k6 2026](https://pflb.us/blog/locust-vs-k6/), [k6 vs Locust 2026](https://techloghub.com/compare/k6-vs-locust).
- **Realistic plant profile** (not internet-scale): 41 machines; assume ≤20 concurrent inspectors at shift start, ≤5 supervisors approving, ≤10 dashboard viewers. Test at **1×, 3×, 10×** that profile to find headroom/breaking point.
- **Scenarios:** (a) shift-start burst — 20 inspectors login + fetch master data + submit FPA with 3 barcode validations; (b) photo sync storm — 20 clients uploading 5×500KB photos after connectivity returns; (c) dashboard — 10 viewers polling summary/trends; (d) mixed soak — 30 min at 1× profile, watch memory/connections/leaks; (e) report generation under load.
- **Thresholds in script** = §5 budgets (`http_req_duration{endpoint:submit}: p(95)<300`, error rate <0.1%, checks >99%). Run against staging/Compose with production-like data volume (seeded ≥100k inspections, photo files present), never against prod.
- **Cadence:** smoke load (1×, 2 min) in CI nightly; full 3×/10× + soak per phase/release; results archived as evidence (§8).

### Image upload performance strategy
Client compresses first (ADR-007: ≤~500KB, long-edge cap); one photo per request (parallelism capped at 2–3, outbox-ordered, retry with backoff + idempotency key); server streams to storage (no full-file memory buffering), validates magic bytes + size, hashes while streaming, thumbnails in background job; `413` limits aligned client/server; presigned direct-to-MinIO upload only if ADR-014 MinIO trigger fires. Measure: upload p95 at 500KB on plant Wi-Fi profile (throttled k6/client test), sync-storm drain time for 100 queued photos.

### Dashboard aggregation benchmarks
Seed 100k–500k inspections across 41 machines/12 months; benchmark summary, per-machine pass-rate, checkpoint-failure pareto, trend-by-day/week queries; record p50/p95 + `EXPLAIN ANALYZE` plans; if p95 >400ms, add composite/partial indexes or a nightly materialised summary table (refreshed incrementally) — decision recorded with evidence, not guesswork.

---

## 8. Measurement evidence format (per phase)
Every phase report includes an evidence block — **no performance claim without it**:

```markdown
## Performance evidence — Phase N (YYYY-MM-DD)
- Commit: <git sha> · Environment: <machine/CPU/RAM, Docker, PG version>
- Dataset: <inspections/checkpoints/photos counts, seed script>
- Commands run: <exact commands>
- Contract tests: <passed/total, duration> · OpenAPI snapshot: unchanged/changed (link diff)
- Load test: <tool+version, scenario, VUs/arrival rate, duration>
  | Endpoint | p50 | p95 | p99 | errors | budget p95 | verdict |
- DB: slowest queries + EXPLAIN ANALYZE summary; query-count tests result
- Upload: photo size, p95, sync-storm drain time
- Regressions vs previous phase: <table or "none">
- Raw outputs: <paths to archived k6 summary JSON / pytest output>
```
Rules: budgets in §5 are pass/fail gates for release; a missed budget is reported as **Partial/Blocked with numbers**, never rounded into a pass; evidence files live in the repo (`docs/evidence/phase-N/`) so Ajju can re-run and verify.

## 9. Sources
- Contract/API testing tooling: https://www.peepsai.com/guides/api-testing-tools · https://skills.lc/kdvlop/webdev-skills/kdvlop-webdev-skills-skills-testing-strategy-skill-md
- Load testing: https://pflb.us/blog/locust-vs-k6/ · https://techloghub.com/compare/k6-vs-locust
- Auth/ORM/testing decisions: `docs/RESEARCH-AND-ADR.md` ADR-009/010/016/017 and its sources.
