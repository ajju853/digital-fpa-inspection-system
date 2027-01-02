# Operator Skill Matrix / ILUO (Module 2)

Levels: `0` Unassigned (No Data — a missing certification row is
never an invented level), `I` trainee (supervised), `L` independent,
`U` can train others, `O` expert/assessor. Expired or revoked
certifications count as level 0 for enforcement; the matrix still
shows the stored level with `EXPIRED` / `EXPIRING_SOON` / `REVOKED`
flags. Single-point risk = machines with fewer than 2 active,
unexpired U/O operators.

## Policy (DEMO until QM confirms)

Shipped default: enforcement `WARN`, minimum independent level `L`,
expiry warning 30 days, default validity 12 months, `is_demo=true`
(amber DEMO badge on web/mobile). Only the Quality Manager can save
policy (`PUT /api/v1/skills/policy`), which clears `is_demo`.
Administrator is view-only on every skill decision.

- **WARN**: an under-level operator may create the FPA inspection;
  `inspections.skill_warning` is stamped and QE gets one deduped
  notification. Existing flows never break.
- **BLOCK**: inspection create is refused with
  `409 SKILL_CERT_REQUIRED` (ranked backup operators in
  `error.details.skill.backups`) unless a QE/QM temporary override
  covers operator + machine (+ inspection when scoped). Overrides
  are capped at 12 hours and the approver can never be the operator
  (four-eyes, DB CHECK + service).
- Certify/revoke/evidence upload: QE/QM (`skills:manage`), assessor
  ≠ operator. Evidence is PDF-only, magic-byte + structurally
  validated server-side.
- Mobile `/skill-check`: own verdict, expired warning, ranked
  backups, and "Request QE Temp Sign-off" (notifies QE; approval
  stays a QE/QM decision — the request itself creates no override).

## OPERATOR 4M change hook

A production change with type `OPERATOR` whose `new_operator`
resolves to exactly one active user (exact username / employee_id /
full name) runs the same gate: WARN stamps `skill_check` on the
event evaluation + deduped QE notification; BLOCK refuses with 409.
An unresolvable free-text name is stamped `NO_DATA` and never blocks
recording the change (the name is never guessed).

## Daily expiry alerts (IST)

There is no generic cron in this codebase (gauge reminders use the
same pattern). Operations schedules, once a day IST:

```
POST /api/v1/skills/expiry-alerts/run   (QE/QM token)
```

Buckets: 30d / 7d / EXPIRED, notified to QE + QM. Dedupe keys
(certification + bucket + expiry date + recipient) make re-runs and
double-scheduling harmless — a second run creates 0 notifications.

## AI Copilot

`skill_cert` is an allowlisted extractor (`SKILL_CERT` source):
ACTIVE certifications only (revoked archives), role scope
Inspector/QE/QM/Admin with inspector owner-only SQL prefilter in the
retriever, store blocked. Evidence file contents are never indexed.
No-op while `AI_ENABLED=0`.

## API

`GET /skills/matrix` · `GET /skills/check?user_id=&machine_id=` ·
`PUT /skills/certifications` ·
`POST /skills/certifications/{id}/evidence` ·
`POST /skills/overrides` · `POST /skills/overrides/request` ·
`PUT /skills/policy` · `POST /skills/expiry-alerts/run` ·
`GET /skills/export?format=excel|pdf`
