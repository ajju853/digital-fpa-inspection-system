# DEMO Seed Framework

Realistic, logically-connected **synthetic** dataset for QA/data testing.
Never production data, never presented as company records.

```bash
cd backend
DATABASE_URL=sqlite:///./demo.db STORAGE_DIR=./storage-demo \
  .venv/bin/python -m seed.demo --inspections 5000 --confirm-demo
```

- Deterministic (fixed RNG seed 20261226), idempotent top-up, never deletes.
  Dates are relative to the seed moment; re-running on a stale demo DB
  (latest inspection >2 days old) adds a recent-dates freshness top-up.
  For a clean demo use a fresh DB file — e2e journeys belong on their own
  isolated DB, and the seed only ever uses the 41 seeded machines
  (E2E/test machines in a reused DB are skipped and flagged by validation).
- Safety: refuses production-looking or unidentified non-local DATABASE_URL;
  `--confirm-demo` required. Demo users `demo.insp01…` etc. (example.com),
  password `Demo@12345` — demo DB only, rotate/disable anywhere else.
- Master: 41 machines (29/7/5, existing convention), 20 Inspectors / 6 QE /
  3 QM / 2 Admins, ~100 parts, DEMO template with 20 synthetic checkpoints
  labelled `[UNAPPROVED]` (official CP placeholders untouched).
- Inspections: ~70% stratified day-by-day over the last 35 days ending
  today (so the 30-day trend chart is always current), ~30% over the
  previous ~11 months; non-uniform machine weights, statuses computed by
  the real backend status engine from scenario inputs
  (targets ≈ Approved 65 / Rejected 15 / Pending 8 / Under Review 7 /
  Draft 5 before review actions shift some records). All 20 demo
  checkpoints are required+enabled.
- Photos: synthetic PNG files in demo storage, linked metadata; submitted
  inspections carry READY INTERNAL/EXTERNAL/BIN_CARD barcode photos.
- Validation: `seed/validation.py` — integrity + dashboard cross-check.
- Performance at 5k measured in docs/evidence/PERFORMANCE.md; larger tiers
  (10k/25k/50k) via `--inspections N` on a throwaway DB.
