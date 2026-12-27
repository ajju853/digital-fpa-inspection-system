# Gauge Calibration Tracker

Gauge master data, calibration history, and backend-enforced blocking of
expired/inactive gauges in inspections. No calibration interval, approved
gauge type, or range is assumed by the system — all of those are company /
Quality configuration (see "Company inputs still needed").

## Rules

- **Calibration status is derived**, never stored: `VALID` (through the due
  date inclusive), `EXPIRED` (from the day after the due date), `INACTIVE`,
  `NO_CALIBRATION`.
- **Expired gauge = blocked, no bypass.** Saving a measurement with an
  expired gauge returns HTTP 422 `CALIBRATION_EXPIRED` with the exact
  message *"Calibration Expired — This gauge cannot be used for this
  inspection."* for every role, including QM/Admin. Inactive and
  never-calibrated gauges are likewise blocked. The check runs in
  `PUT /inspections/{id}/checkpoints` before any row is mutated, and again
  as a submit gate.
- **Historical snapshot.** Each accepted measurement stores a frozen
  validity snapshot (gauge code/type/serial/range, certificate number,
  calibration + due dates, status at use) on `gauge_usages`. A later
  renewal or expiry never rewrites it; re-saving the *same unchanged*
  measurement keeps the snapshot, while entering a *changed* value
  re-validates the gauge at that moment.
- **Append-only calibration history.** Certificate number/dates change only
  via `POST /gauges/{id}/calibrations`; gauge PATCH rejects those fields.
  Gauges are soft-deactivated, never hard-deleted.
- **Certificates** attach per calibration record (PDF/JPEG/PNG, ≤10 MB,
  server-generated object key, SHA-256 kept). PDFs are structurally
  validated (trailer/xref/catalog; active content and encryption
  rejected), image certificates are decode-verified and EXIF/GPS-stripped.
  Re-uploading different bytes creates a new certificate **version**
  (prior file retained; audit log carries before/after SHA-256);
  re-uploading identical bytes is idempotent. Downloads verify the
  stored SHA-256 before serving (SEC-FPA-029).

## Checkpoint configuration (Quality Engineer)

In the checkpoint version `config` JSON (frozen into each inspection
snapshot at creation):

```json
{
  "gauge_required": true,
  "gauge_types": ["Micrometer", "Vernier Caliper"],
  "gauge_range": {"min": 0, "max": 25, "unit": "mm"}
}
```

- `gauge_required`: a result is only accepted with a valid gauge attached
  (selected or scanned by gauge code/serial).
- `gauge_types` (optional): approved gauge types for this checkpoint.
- `gauge_range` (optional): range the gauge must cover. Without it, the
  checkpoint `numeric_min`/`numeric_max` + `unit` are used when both are
  configured. A measurement outside the gauge's own range is always blocked.

## RBAC

| Permission | Roles | Covers |
|---|---|---|
| `gauges:read` | Inspector, QE, QM, Admin | list, detail, scan lookup, calibration history, certificate download |
| `gauges:manage` | QM, Admin | register/edit/deactivate, renewals, certificate upload, expiry reminders, expired/upcoming reports, usage history |

Inspectors cannot create/edit gauges or bypass expiry; the API enforces
this, UI hiding is only clarity.

## Endpoints (`/api/v1`)

- `GET /gauges` (`q`, `gauge_type`, `is_active`, `status`, paging)
- `POST /gauges` · `GET/PATCH/DELETE /gauges/{id}` (DELETE = deactivate)
- `GET /gauges/lookup?code=` — scan lookup by gauge code or serial number
- `GET/POST /gauges/{id}/calibrations` — history / record renewal
- `POST/GET /gauges/{id}/calibrations/{record_id}/certificate`
- `GET /gauges/expired` · `GET /gauges/upcoming?within_days=` (QM/Admin reports)
- `GET /gauges/{id}/usage` — usage history with validity snapshots (QM/Admin)
- `POST /gauges/reminders/run` `{within_days}` — in-app notifications to
  QM/Admin, idempotent per gauge+due date; window may instead be set via
  the `gauges.reminder_window_days` application setting. No external
  notification is sent.
- Inspection integration: `PUT /inspections/{id}/checkpoints` items accept
  `gauge_id` (selected) or `gauge_code` (scanned code/serial) plus
  `measurement_unit`; inspection detail returns `gauge_usages` and a
  per-checkpoint `gauge` snapshot.

## Clients

- **Mobile** checkpoint detail: gauge section for gauge-required (and
  numeric) checkpoints — select from list or scan gauge code/serial;
  expired/inactive gauges show the blocking message and cannot be selected.
  Checklist + completeness gate flag gauge-required results without a gauge.
- **Web** `/gauges`: register/edit, renewal, certificate upload/download,
  calibration + usage history, expired/upcoming reports, expiry reminders.

## Company inputs still needed

1. Real gauge register (codes, types, serials, ranges, resolutions,
   certificates, calibration/due dates) — none is seeded or invented.
2. Which checkpoints require a gauge, approved gauge types, and required
   ranges per checkpoint (QE config above).
3. Reminder window in days (`gauges.reminder_window_days` setting or the
   web page window input) — no default interval is assumed.
4. Calibration agency naming / certificate format conventions, if the
   company wants them validated beyond free text + PDF/JPG/PNG attachment.
