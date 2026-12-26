# UAT Test Cases — Digital FPA Inspection System

| ID | Scenario | Steps | Expected |
|---|---|---|---|
| UAT-01 | Inspector login | Login inspector01 | Home with role-aware tabs; wrong password rejected; lockout after 5 fails |
| UAT-02 | Machine QR scan | Scan MLD-01 QR label | Machine identified with area; invalid QR shows clear error |
| UAT-03 | Happy path FPA | Part → 3 barcodes → checkpoints → grade → photo → submit | Reference number generated; status per configured rules (UNDER_REVIEW until QE configures) |
| UAT-04 | NG checkpoint | Mark enabled checkpoint NG, submit | REJECTED (if ng_policy=REJECT) or UNDER_REVIEW; QE notified |
| UAT-05 | Incomplete submit | Submit without bin-card barcode | 422 with missing list; draft stays editable |
| UAT-06 | Duplicate barcode | Reuse internal barcode | DUPLICATE_WARNING shown; policy applied |
| UAT-07 | Manual barcode | Manual entry without reason | Rejected; with reason accepted + audited |
| UAT-08 | Offline inspection | Airplane mode, complete draft, go online | Draft syncs once (idempotent), no duplicate record |
| UAT-09 | QE review | QE approves UNDER_REVIEW with comment | APPROVED; inspector notified; audit entry |
| UAT-10 | Four-eyes | Inspector tries approve own | 403 |
| UAT-11 | Revision | QE requests revision | New draft revision 2 pre-filled; original unchanged |
| UAT-12 | Template config | QE edits CP-01, QM publishes | New inspections use new version; history snapshots unchanged |
| UAT-13 | Dashboard | QM opens dashboard | Totals match DB; Pareto shows NG checkpoints |
| UAT-14 | Reports | Generate R1 PDF + R7 Excel | Files download; data matches register |
| UAT-15 | Admin users | Admin creates inspector, assigns role | User can login, must change password |
| UAT-16 | Photo evidence | Upload fake image file | Rejected/quarantined; real photo READY + viewable by QE |
| UAT-17 | 41 machines | Machines list filter by area | 29 Moulding / 7 Assembly / 5 Firewall |
| UAT-18 | Audit trail | QM opens audit logs | Login, submit, review, report actions present |
