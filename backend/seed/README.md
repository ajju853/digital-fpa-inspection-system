# DEMO Seed Framework

Realistic, logically-connected **synthetic** dataset for QA/data testing.
Never production data, never presented as company records.

```bash
cd backend
DATABASE_URL=sqlite:///./demo.db STORAGE_DIR=./storage-demo \
  .venv/bin/python -m seed.demo --inspections 5000 --confirm-demo
```

- Deterministic (fixed RNG seed 20261226), idempotent top-up, never deletes.
- Safety: refuses production-looking or unidentified non-local DATABASE_URL;
  `--confirm-demo` required. Demo users `demo.insp01…` etc. (example.com),
  password `Demo@12345` — demo DB only, rotate/disable anywhere else.
- Master: 41 machines (29/7/5, existing convention), 20 Inspectors / 6 QE /
  3 QM / 2 Admins, ~100 parts, DEMO template with 20 synthetic checkpoints
  labelled `[UNAPPROVED]` (official CP placeholders untouched).
- Inspections: distributed over 12 months, non-uniform machine weights,
  statuses computed by the real backend status engine from scenario inputs
  (targets ≈ Approved 65 / Rejected 15 / Pending 8 / Under Review 7 /
  Draft 5 before review actions shift some records).
- Photos: synthetic PNG files in demo storage, linked metadata.
- Validation: `seed/validation.py` — integrity + dashboard cross-check.
- Performance at 5k measured in docs/evidence/PERFORMANCE.md; larger tiers
  (10k/25k/50k) via `--inspections N` on a throwaway DB.
