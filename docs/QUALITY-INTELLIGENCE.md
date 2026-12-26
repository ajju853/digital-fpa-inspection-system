# Advanced Quality Intelligence — HLD/LLD

Repeat-Defect Detection & Alerts · Machine Health Score · Automated Shift
Handover. Integrated into the existing FPA platform (not a separate app).
Implemented 2026-12-26 on `feat/complete-system`.

> **Non-invention rule (binding):** every threshold, weight, band and shift
> timing below is **configuration** stored in the database and versioned.
> Seeded values are clearly-marked **DEMO/proposed** defaults. They are not
> official factory defect limits, not official company quality standards,
> and the health score is not a certified predictive-maintenance result.
> Checkpoint names/limits and Grade B/C rules remain Quality-configured
> placeholders, unchanged by this feature.

## 1. Architecture

Backend package `backend/app/intelligence/` (adapted to existing
conventions: FastAPI routers, SQLAlchemy models, Alembic, RBAC permissions,
audit hash-chain, in-app notifications):

| Module | Responsibility |
|---|---|
| `defect_detection.py` | Rule-based NG pattern detection (machine + area scope, surge) |
| `quality_alerts.py` | Alert lifecycle, overdue auto-escalation |
| `machine_health.py` | 0–100 quality-health scoring, ranking, history |
| `shift_handover.py` | Shift summary generation, acknowledgement workflow, PDF |
| `analytics.py` | Dashboard aggregates derived from DB records |
| `router.py` | 28 routes under `/api/v1/intelligence` |
| `models.py` / `schemas.py` / `common.py` | Entities, request validation, DEMO defaults + serializers |

Detection also runs **automatically on inspection submit** (savepoint —
detection failure never fails the submission) and on demand via
`POST /intelligence/alerts/run-detection`.

Mobile: `mobile/app/intelligence.tsx` hub + `alerts.tsx`,
`machine-health.tsx`, `shift-handover.tsx`, `defect-history.tsx`.
Web: `web/src/pages/QualityIntelligence.tsx`.

## 2. Data model (Alembic `85e88a1a1c71`, 11 tables)

`quality_alert_configs`, `defect_patterns`, `repeat_defect_alerts`,
`alert_acknowledgements`, `health_score_configurations`,
`machine_health_scores`, `machine_health_score_history`,
`production_shifts`, `shift_handover_records`, `shift_handover_items`,
`handover_acknowledgements`.

Key integrity rules enforced in the DB, not just code:

- **Alert dedupe:** `repeat_defect_alerts.open_pattern_key` is unique and
  set only while the alert is OPEN/ACKNOWLEDGED/ESCALATED; resolving or
  closing nulls it, so a genuine recurrence raises a fresh alert while two
  racing detection runs cannot both insert an unresolved alert.
- **Duplicate handover prevention:** unique `(shift_id, period_start)`;
  regenerating returns the existing record with `created: false`.
- **Acknowledgement uniqueness:** unique `(handover_id, ack_role)`.
- **Score history:** append-only `machine_health_score_history` row per
  computation; scores carry `config_version` so historical scores keep the
  model version that produced them.

## 3. Phase 1 — Repeat-defect detection

- Counts NG checkpoint verdicts on **submitted** inspections only, by
  DISTINCT inspection. Duplicate submissions cannot inflate counts:
  `(inspection, checkpoint)` is unique, idempotent submit replays create
  no rows, and inspections superseded by a completed revision are excluded.
- Scopes: **MACHINE** (same checkpoint NG repeatedly on one machine) and
  **AREA** (same checkpoint NG across ≥2 machines in one production area).
- Configurable (versioned `quality_alert_configs`): `min_repeat_count`,
  `window_hours`, severity ladder, `escalation_hours`, surge multiplier/min
  count, area detection on/off, responsible role.
  DEMO defaults: min 3 NG / 8 h; severity LOW≥3, MEDIUM≥4, HIGH≥6,
  CRITICAL≥9; escalation deadline +4 h; surge = ≥3 NG and ≥2× previous
  window. **Proposed values — Quality must configure official ones.**
- Example: MLD-08 Checkpoint CP-04 NG ×5 within 8 h → MEDIUM alert to the
  responsible Quality Engineer and Quality Manager (in-app notification;
  no external notifications are sent).
- Lifecycle: OPEN → ACKNOWLEDGED → ESCALATED → RESOLVED → CLOSED (+ ASSIGN).
  Resolve/close require remarks. OPEN alerts past their escalation
  deadline auto-escalate. Every transition is audited and recorded in
  `alert_acknowledgements`. Only `quality_alerts:manage` (QE/QM/Admin) may
  transition — unauthorized closure is rejected with 403.
- Dashboard: active alerts, by severity, machine-wise repeats, most
  frequent NG checkpoints, unresolved patterns, daily historical trends.

## 4. Phase 2 — Machine health score

Proposed model (configurable + versioned `health_score_configurations`):
rejection rate 40%, repeat-defect frequency 30%, NG checkpoint severity
20%, unresolved alerts 10%. Each component scores 0–100 (100 = no quality
concern observed) and is weighted; weights must sum to 1.0 (validated).

Proposed bands (labelled as such in UI/API): 90–100 Excellent, 75–89 Good,
60–74 Needs Attention, 40–59 Poor, 0–39 Critical.

- Periods: DAILY / WEEKLY / MONTHLY rolling windows; ranking across all 41
  machines; production-area comparison; per-machine history/trend;
  explanation lines (top contributing issues, e.g. "Repeated NG at
  Checkpoint CP-14 (4 times in period)").
- **Insufficient data:** below `min_inspections` (DEMO default 5) the score
  is `null`, category `INSUFFICIENT_DATA` — a machine is never classified
  healthy on insufficient data, and ranks after all scored machines.
- API/UI always carry the disclaimer: quality-health indicator from
  inspection records; proposed bands/weights; not a certified
  predictive-maintenance result.

## 5. Phase 3 — Automated shift handover

- `production_shifts`: configurable timings **per production area** with
  IANA timezone. Seeded DEMO shifts (06–14 / 14–22 / 22–06 Asia/Kolkata,
  `is_demo=true`) — **the plant must confirm real timings**; overnight
  shifts and DST transitions are handled via `zoneinfo`.
- Generation: automatic (`POST /handovers/generate-due` — most recently
  completed instance per active shift, idempotent; intended for a
  scheduler) or manual (`POST /handovers/generate` with optional
  `shift_date`). Backend calculates the summary from real records: total /
  approved / rejected / pending / under-review inspections, NG checkpoint
  summary, repeat-defect alerts, machines requiring attention (daily
  health), unresolved issues, pending QE reviews, open escalations.
  Unresolved issues persist as OPEN `shift_handover_items`.
- Workflow: GENERATED → outgoing review (OUTGOING ack) → incoming
  acknowledgement (INCOMING ack, **must be a different user**) → COMPLETED.
  Both acknowledgements timestamped; duplicates rejected (409); incoming
  before outgoing rejected (409). Full audit trail; PDF export
  (`GET /handovers/{id}/pdf`, audited).

## 6. Security / RBAC

New permissions: `quality_alerts:read/manage`, `machine_health:read/manage`,
`shift_handover:read/manage`, `intelligence:configure`.
Inspector: read alerts/health/handover + acknowledge handovers (mobile
pending-issue acknowledgement). QE: + alert transitions, handover
generation. QM: + configuration. Administrator: all except
`inspections:review` (existing separation of duties preserved).
Configuration changes create new versions and are audited; scores cannot
be edited through the API (computed only, history append-only).

## 7. API routes (28)

```
GET  /intelligence/dashboard                  GET  /intelligence/defect-history
GET  /intelligence/alerts                     POST /intelligence/alerts/run-detection
POST /intelligence/alerts/escalate-overdue    GET  /intelligence/alerts/{id}
POST /intelligence/alerts/{id}/acknowledge|escalate|resolve|close|assign
GET|PUT /intelligence/alert-config
GET  /intelligence/machine-health             GET  /intelligence/machine-health/areas/comparison
GET  /intelligence/machine-health/{machine_id}            .../{machine_id}/history
GET|PUT /intelligence/health-config
GET|POST /intelligence/shifts                 PATCH /intelligence/shifts/{id}
GET  /intelligence/handovers                  POST /intelligence/handovers/generate
POST /intelligence/handovers/generate-due     GET  /intelligence/handovers/{id}
POST /intelligence/handovers/{id}/acknowledge GET  /intelligence/handovers/{id}/pdf
```

## 8. Testing & evidence

- `backend/tests/test_quality_intelligence.py` — 18 tests: repeated NG,
  different checkpoints same machine, same checkpoint different machines,
  time windows, below-threshold, area scope, surge, alert dedupe (incl.
  DB-constraint concurrency guard), superseded-inspection exclusion,
  lifecycle/RBAC/remarks/recurrence, health calculation + weighted-math
  cross-check, insufficient-data, ranking/area comparison (41 machines,
  29/7/5), config versioning/validation, shift overnight + DST boundary,
  handover generation/duplicate/ack validation/PDF, generate-due
  idempotence, dashboard-vs-SQL cross-check.
- 28 contract cases added to `tests/test_api_contract_full.py` (route
  coverage meta-test enforces a case per route).
- Analytics validated against the seeded 5,000-inspection DEMO dataset
  with independent SQL cross-checks (see evidence in commit/PR notes).
- Migration upgrade → downgrade → upgrade verified; `alembic check` clean.

## 9. Blocked / needs company input

Official alert thresholds/severity ladder, health weights/bands sign-off,
real shift timings per area, responsible-person assignment rules, and a
scheduler deployment for automatic handover generation + overdue
escalation (endpoints are idempotent and scheduler-ready). No production
deployment or real external notifications without Ajju's approval.
