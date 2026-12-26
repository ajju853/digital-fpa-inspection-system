# Requirement Traceability (summary)
| Requirement | Implementation | Evidence |
|---|---|---|
| 41 machines 29/7/5, QR each | seed.py, machines + machine_qr_codes | test_health_and_seed_counts, test_qr_validate |
| 20 checkpoints configurable, no invented names | CP-01..20 placeholders disabled, template versions | test_inspection_lifecycle..., test_template_configuration... |
| 3 barcodes traceability | inspection_barcodes, duplicate warning, manual+reason, lookup | test_duplicate_barcode..., test_incomplete... |
| Grade A/B/C references, no invented rules | surface_grades + reference_photos, grade_policy in rule_set | status engine tests |
| Backend status calculation | services.calculate_status pure function | test_status_engine.py (10 tests) |
| Roles RBAC backend-enforced | permissions registry + require_permission | test_auth_failures_and_rbac, contract meta-tests |
| Photo evidence secure | magic-byte check, quarantine, object storage dir, authorized download | test_photo_upload_flow... |
| Review + revision, immutable original | quality_reviews, inspection_revisions | test_revision_flow... |
| Reports R1-R10 Excel/PDF | reports.py openpyxl/reportlab, formula-injection guard | test_reports_dashboard_audit_sync |
| Notifications in-app, push sandbox | notifications dedupe_key, push_devices | lifecycle test |
| Offline drafts + sync | mobile outbox + idempotency keys + sync/reference-data | test_idempotent_create_and_submit; mobile tests |
| Audit trail | audit_logs append-only | audit assertions in tests |
| API contract checking | response_model everywhere + meta-tests in CI | test_contract.py |
| Performance budgets | indexes, cursor pagination, measured p95 | docs/evidence/PERFORMANCE.md |
| Docker/CI | docker-compose.yml, .github/workflows/ci.yml | runtime Partial (no Docker on dev machine) |
