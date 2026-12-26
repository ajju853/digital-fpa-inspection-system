# Repeat-Defect Warning & Change-Trigger FPA

Two features built on the existing Quality Intelligence repeat-defect alerts
(`docs/QUALITY-INTELLIGENCE.md`) — they do not duplicate alert detection.

**No invented quality standards.** Every window/threshold/trigger rule below
is configuration. Shipped defaults are proposed/DEMO values, labelled as
such in API responses and UI, until Quality configures official values.

## 1. Repeat-defect warning at inspection start

Read-only, **warning only**: it never blocks starting/submitting an
inspection and never pre-marks a checkpoint NG. The inspector judges every
checkpoint fresh.

### Endpoints

| Endpoint | Permission | Purpose |
|---|---|---|
| `GET /api/v1/machines/{machine_id}/repeat-defects?part_id=&part_revision_id=&window_hours=&lookback=` | `quality_alerts:read` | Warning before creating an inspection |
| `GET /api/v1/inspections/{inspection_id}/previous-defects` | `quality_alerts:read` + owner/reviewer (else 404) | Same warning in a draft's context; the inspection itself is excluded and never modified |
| `GET /api/v1/repeat-defect-warning/config` | `quality_alerts:read` | Current window/threshold |
| `PUT /api/v1/repeat-defect-warning/config` | `quality_alerts:manage` (QE/QM/Admin) | QE-configurable window/threshold |

### Payload

Three separately labelled scopes, so machine-level history is never confused
with part-level history:

- `machine_history` — this machine, any part (same machine + checkpoint)
- `machine_part_history` — this machine + this part (same machine + part)
- `part_history` — this part on any machine

Each scope: `inspections_considered`, `has_previous_ng`,
`repeat_checkpoint_count`, per-checkpoint aggregates (`ng_count`,
`is_repeat`, `consecutive_ng` streak, `frequency`, `last_ng_at`,
`last_inspector_name`, `last_remark`, `latest_inspection_status`,
`alert_status`, `resolution_state`, full `occurrences`), and
`last_inspections` (default last 5, newest first, with NG checkpoint codes).

Counting rules match defect detection: submitted inspections only
(`submitted_at` set, not DRAFT), superseded-by-completed-revision excluded,
legacy `verdict=UNSET` + `result_value=NG` still counts.

`resolution_state` reuses the intelligence alert lifecycle:
`UNRESOLVED` (open/acknowledged/escalated alert) → `UNDER_REVIEW` (latest NG
inspection under review) → `RESOLVED` (alert resolved/closed after the last
NG, or latest inspection approved/closed) → `RECORDED` otherwise (including
NG recurring after a resolved alert).

Photo identity (`id`, caption, content type — never object keys) is returned
only when the caller is authorized for the source inspection
(reviewer/dashboard/owner); other callers get `photo_count` +
`photos_redacted: true`.

Defaults (DEMO/proposed): `window_hours=168` (7 days),
`min_repeat_count=2` (controls only the "repeat" highlight — a single
previous NG is still shown), `lookback_inspections=5`. Saving unchanged DEMO
values keeps `is_demo: true`.

### UI

- Mobile: warning panel on the part-selection screen (inspection start) —
  previous NG checkpoints, repeat count/streak, last date, inspector,
  remarks, resolution state, "View defect history" link; calm empty state;
  load failure shows retry, never a fake all-clear.
- Web: Quality Intelligence → **Change-Trigger FPA** tab shows the same
  warning for the selected machine/part.

## 2. Change-trigger FPA

Production change → configured trigger rules → PENDING FPA requirement →
in-app notification to Inspector + Quality Engineer → QE review / fulfilment.

### Data model (`backend/app/fpa_trigger_models.py`, migration `a1f9c2d4e6b7`)

- `production_change_events` — machine, area, part/revision (optional),
  `change_types` (MOULD/MATERIAL/OPERATOR/SHIFT/OTHER, multi-select),
  previous/new mould, material, operator, shift, operator name, shift name,
  reason, notes, `changed_by` (authenticated user), `occurred_at`, frozen
  `evaluation` + `config_version`. Mould/material/operator/shift are
  free-text identifiers because no master tables exist for them — inventing
  master data would be fabrication.
- `fpa_requirements` — 1:1 with the change event (unique FK), machine/part,
  status `PENDING → CONFIRMED → FULFILLED` or `→ WAIVED`, `reasons`,
  linked inspection, QE review fields. Never deleted by the API.
- `change_trigger_configs` — versioned rules/exclusions/minimum conditions,
  one active version (same pattern as `QualityAlertConfig`).

Migration is non-destructive (three new tables) and chains from
`85e88a1a1c71`, the last committed head at authoring time; parallel feature
migrations from the same head need an Alembic merge revision on integration.

### Rules (defaults are DEMO/proposed)

| Change type | Default |
|---|---|
| MOULD | enabled |
| MATERIAL | enabled |
| OPERATOR | enabled |
| **SHIFT** | **disabled — a shift change is not assumed to need FPA; Quality must explicitly enable it** |
| OTHER | disabled |

Minimum conditions (configurable): `require_reason` (default on),
`suppress_duplicate_pending` (an already-open requirement for the same
machine/part covers a second change — no duplicate), and
`suppress_if_approved_fpa_after_change` (an approved FPA submitted after the
change means no new requirement; the approved record is never touched).
Exclusions: machine/part/area id lists never raise a requirement (the event
is still recorded and audited).

Duplicate prevention: `client_event_id` is unique. Replaying the same event
returns `200 {duplicate: true}` with the original event/requirement — never
a second requirement or notification. A different user reusing the id gets
409.

Safety invariants: nothing auto-approves; linking an inspection to fulfil a
requirement does not change that inspection (a DRAFT cannot fulfil; machine
and part must match); an approved FPA is never modified or deleted;
notifications are in-app only (existing `Notification` table, deduped per
requirement+user); every transition is in the hash-chained audit log.

### Endpoints

| Endpoint | Permission |
|---|---|
| `POST /api/v1/production-changes` (201, or 200 on replay) | `inspections:create` |
| `GET /api/v1/production-changes` / `/{id}` | `inspections:read` (non-reviewer: own records only, else 404) |
| `GET /api/v1/fpa-requirements?status=&machine_id=&part_id=` (default open) / `/{id}` | `inspections:read` (operational work queue) |
| `POST /api/v1/fpa-requirements/{id}/review` `{action: CONFIRM\|WAIVE, remarks}` | `inspections:review` (QE/QM only; waive needs remarks) |
| `POST /api/v1/fpa-requirements/{id}/link-inspection` | `inspections:create` + own inspection or reviewer |
| `GET /api/v1/change-trigger-config` | `quality_alerts:read` |
| `PUT /api/v1/change-trigger-config` | `quality_alerts:manage` (QE/QM/Admin) |

Existing permissions are reused deliberately so already-seeded databases
work without a permission migration.

### UI

- Mobile: **Production change** screen (Quality Intelligence hub) — machine/
  part pickers, change-type multi-select, previous/new values, reason,
  outcome message, pending-requirements list with reasons, QE confirm/waive.
  One `client_event_id` per form instance makes double-taps safe.
- Web: Quality Intelligence → **Change-Trigger FPA** tab — same form,
  pending-requirements table with QE review, trigger-rule toggles.

## Tests

- Backend: `backend/tests/test_repeat_defect_warning_change_trigger.py`
  (previous NG, multiple repeats, streak, resolved state, different parts
  same machine, windows, empty history, never-marks-NG, authz; mould/
  material/operator/shift triggers, disabled trigger, duplicate event,
  duplicate pending, approved-FPA preservation, notifications, QE review,
  link/fulfil, validation, exclusions).
- Mobile: `mobile/__tests__/fpa-triggers.test.ts` (panel summary, form
  validation, outcome copy, requirement ordering).
- Web: `web/src/fpaTriggers.test.ts` (same pure helpers).

## Limitations / missing inputs

- Mould/material/operator have no master data; identifiers are free text
  until Quality provides masters.
- Default trigger rules and warning window/threshold are proposed values —
  Quality must confirm official rules (especially whether shift change
  should ever trigger FPA).
- Fulfilment is an explicit link action; there is no automatic matching of
  a submitted inspection to an open requirement.
- No external notifications (in-app only), per scope.
