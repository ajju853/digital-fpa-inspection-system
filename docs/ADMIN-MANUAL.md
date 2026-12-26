# Administrator Manual (summary)
- **Deploy:** cp .env.example .env (strong POSTGRES_PASSWORD + JWT_SECRET),
  docker compose up --build. API :8000, Web :5173, Postgres internal.
- **First setup:** seed creates 41 machines (rename codes/names to plant
  reality), 20 CP placeholders, grades A/B/C. Create real users; disable demo
  users (SEED_DEMO_USERS off in production).
- **Quality configuration:** QE edits checkpoint labels/criteria/limits in a
  template draft + rule_set (ng_policy, grade_policy); QM publishes. Until
  then inspections route to UNDER_REVIEW by design.
- **QR labels:** Machines → QR label PDF per machine; replace QR if label lost
  (old payload revoked automatically).
- **Backups:** nightly pg_dump + storage volume snapshot, off-host copy,
  quarterly restore rehearsal. Retention target 7 years (settings
  retention.years), purge only with QM approval flag + audit.
- **Settings:** barcode patterns, duplicate policy, four-eyes, photo limits,
  company name for reports — all audited.
- **Never:** share admin password, edit DB rows directly, delete inspections.
