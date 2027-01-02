"""Permission registry and seeded role mapping.

Ajju's recommended RBAC matrix (Inspector / QE / QM / Administrator):
Dashboard View/Yes/Yes/Yes; Review No/Yes/Yes/View;
Inspections Own/Yes/Yes/View; Reports No/Yes/Yes/Yes;
QI No/Yes/Yes/View; Machines No/View/View/Yes; Parts No/View/View/Yes;
QR No/No/View/Yes; Bulk No/No/View/Yes; Templates No/View/Yes/View;
Grades No/View/Yes/View; Golden View/View/Yes/View;
Gauges No/Yes/Yes/Yes; Users No/No/View/Yes; Audit No/View/Yes/Yes;
Notifications Own/Own/Own/Yes; Settings No/No/View/Yes.

"No" is the management/web page, not the operational mobile flow: an
Inspector keeps the read-only operational selects needed to run an
inspection (machines/parts/checkpoints/grades/golden/gauges) and the
repeat-defect warning, under dedicated operational permissions that do
not open the corresponding management pages or the QI hub.

Separation of duties baked into the grants below:
- Administrator is an explicit list, never "all permissions": no
  inspection create/update/submit/delete/review, no photo upload, no
  template/grade/golden manage or publish, no QI manage/configure.
  Admin views the review queue (review_queue:read) but cannot decide.
- Only QM manages/publishes quality standards (templates, grades,
  golden samples); QE views them.
- Only Administrator manages machines/parts/QR/bulk/users/settings.
- Nobody approves their own inspection (enforced in the review route,
  independent of these grants).
"""

PERMISSIONS = [
    "users:read", "users:manage",
    "machines:read", "machines:manage",
    "parts:read", "parts:manage",
    "templates:read", "templates:manage", "templates:publish",
    "checkpoints:read",
    "grades:read", "grades:manage",
    "golden_samples:read", "golden_samples:manage",
    "qr_labels:read", "qr_labels:manage",
    "bulk_import:read", "bulk_import:manage",
    "inspections:create", "inspections:read", "inspections:update",
    "inspections:submit", "inspections:delete", "inspections:review",
    "review_queue:read",
    "photos:upload",
    "reports:read", "reports:generate",
    "dashboard:read", "audit:read",
    "settings:read", "settings:manage",
    "notifications:read_all",
    # Advanced Quality Intelligence (repeat-defect alerts, machine health,
    # shift handover). Thresholds/bands/shift timings are configuration,
    # never invented factory limits — see docs/QUALITY-INTELLIGENCE.md.
    # repeat_defect_warning:read is the operational inspection-start
    # warning only; it does not open the QI hub/alerts.
    "quality_alerts:read", "quality_alerts:manage",
    "machine_health:read", "machine_health:manage",
    "shift_handover:read", "shift_handover:manage",
    "intelligence:configure",
    "repeat_defect_warning:read",
    # Gauge Calibration Tracker: read for every role (select + status),
    # manage (register/renew/certificates/reports) QE + QM + Administrator.
    "gauges:read", "gauges:manage",
    # Phase 1 FPA validity + unified release gate: read for every role
    # (validity badge / release status), release check + validity-policy
    # manage QE/QM only. Administrator is view-only (never release,
    # never quality approve); Inspector can view but cannot release.
    "release_gate:read", "release_gate:release", "fpa_validity:manage",
    # Phase 2 Containment/Quarantine: read every role (Admin view-only);
    # create/move Inspector/QE/QM; release/scrap/rework QE/QM only with
    # four-eyes holder != releaser (Inspector + Admin never release).
    "containment:read", "containment:create", "containment:move",
    "containment:release",
    # Phase 3 NCR + 8D/CAPA (severity-based): read every role (Admin
    # view-only, never verify/close); manage QE/QM; update_own
    # Inspector/QE/QM complete own assigned CAPA action; verify
    # QE/QM four-eyes; close QM only (Inspector cannot close).
    "ncr:read", "ncr:manage", "ncr:update_own", "ncr:verify",
    "ncr:close",
    # Phase 4 Patrol (2-hourly) + Changeover Clearance: patrol read
    # every role (Admin view-only); run (mark running / start slot)
    # Inspector/QE/QM; skip QE/QM (Inspector never skips); config QM
    # only. Changeover read every role; create (start/scan/checks/
    # photos) Inspector/QE/QM; clear/block QE/QM four-eyes
    # (Inspector cannot clear, Admin view-only).
    "patrol:read", "patrol:run", "patrol:skip", "patrol:config",
    "changeover:read", "changeover:create", "changeover:clear",
    # SQM Phase 1 (internal-only V1, no external supplier login):
    # sqm:read every internal role (Admin view-only quality);
    # sqm:manage QE/QM (supplier master + ASL); sqm:approve_vendor
    # QM only (vendor status + GRN waiver — Inspector/QE/Admin
    # never approve/block); iqc:receive STORE_RECEIVER/QE/QM create
    # GRN/lots only (receiver != IQC inspector in SQM-2, receiver
    # cannot approve vendors; Inspector views GRNs, never receives).
    "sqm:read", "sqm:manage", "sqm:approve_vendor", "iqc:receive",
    # SQM Phase 2 IQC: iqc:inspect Inspector/QE/QM run IQC (never
    # the GRN receiver — segregation enforced server-side, audited;
    # Store + Admin cannot inspect). iqc:release QE/QM + Store
    # issue ACCEPTED lots only (blueprint p.7: Store ACCEPTED ONLY;
    # Inspector never releases, Admin view-only). A hold/rejected/
    # expired lot is 409 for everyone.
    "iqc:inspect", "iqc:release",
    # SQM Phase 3 scorecard/SCAR/reports: sqm:reports QE/QM/Admin
    # (Admin view-only, never quality-approve; Inspector/Store no
    # vendor reports); sqm:scorecard_config QM only (weights/tiers);
    # sqm:scar_manage QE/QM issue + log supplier reply + monitoring;
    # sqm:scar_close QM only (Inspector/Admin never close a SCAR).
    "sqm:reports", "sqm:scorecard_config", "sqm:scar_manage",
    "sqm:scar_close",
    # AI RAG Gemma3 Copilot: ai:use every role (retrieval is still
    # hard-RBAC-prefiltered per role/owner in SQL); ai:admin QM +
    # Administrator only (index status/reindex). Copilot drafts only:
    # neither grant can approve/reject/close anything.
    "ai:use", "ai:admin",
    # Module 1 Dispatch & Label Verification Gate: dispatch:read
    # Inspector own/view + Store/QE/QM + Admin view; dispatch:verify
    # (create session / scan / close) Store/QE/QM only — Inspector
    # and Administrator never verify; dispatch:waive QM only
    # (four-eyes approver != scanner, DB CHECK + service).
    "dispatch:read", "dispatch:verify", "dispatch:waive",
    # Module 2 Operator Skill Matrix / ILUO: skills:read matrix +
    # export (Inspector/QE/QM/Admin view); skills:check verdict +
    # ranked backups + temp sign-off request (Inspector/QE/QM);
    # skills:manage certify/revoke/evidence/override QE+QM only
    # (policy PUT additionally QM-role-checked; Admin view-only,
    # Store Receiver no skill surface).
    "skills:read", "skills:check", "skills:manage",
    # Module 3 COPQ Cockpit (financial): copq:read QE/QM/Admin view
    # (Admin view-only financial; Inspector/Store never see costs);
    # copq:configure QM only (cost master + rates).
    "copq:read", "copq:configure",
    # Module 4 Customer Complaints & Debit Notes: read Inspector
    # (assigned only, object scope) / QE / QM / Admin (view-only);
    # manage QE/QM; debit_note:approve QM only, four-eyes
    # server-side. Admin never approves financial notes; Store
    # Receiver gets no complaint access at all.
    "complaints:read", "complaints:manage", "debit_note:approve",
    # Module 5 Mold Life & Shot-Count PM: read Inspector/QE/QM/Admin;
    # log_shots Inspector/QE/QM; manage QE (PM work) + QM/Admin
    # (master data), QM-only lock mode, QE/QM 4-eyes PM verify
    # (role checks in routers_molds; Admin never PM-verifies).
    "molds:read", "molds:log_shots", "molds:manage",
]

_QI_READ = ["quality_alerts:read", "machine_health:read",
            "shift_handover:read"]
_QI_MANAGE = ["quality_alerts:manage", "machine_health:manage",
              "shift_handover:manage", "intelligence:configure"]
_INSPECTION_WORK = ["inspections:create", "inspections:read",
                    "inspections:update", "inspections:submit",
                    "inspections:delete", "photos:upload"]

ROLES = {
    "INSPECTOR": ("Inspector", [
        # Operational mobile reads only (no management pages).
        "machines:read", "parts:read", "checkpoints:read",
        "grades:read", "golden_samples:read", "gauges:read",
        "dashboard:read",  # View
        *_INSPECTION_WORK,  # own records only (object-level rule)
        "repeat_defect_warning:read", "release_gate:read",
        "containment:read", "containment:create", "containment:move",
        "ncr:read", "ncr:update_own",
        "patrol:read", "patrol:run",
        "changeover:read", "changeover:create",
        "sqm:read", "iqc:inspect",  # IQC own lots; never receive/release/approve vendor
        "dispatch:read",  # own/view only; never verify or waive
        "skills:read", "skills:check",  # own verdict + backups; never certify
        "complaints:read",  # assigned complaints only (object scope)
        "molds:read", "molds:log_shots",
        "ai:use",
    ]),
    "QUALITY_ENGINEER": ("Quality Engineer", [
        "machines:read", "parts:read",  # View
        "templates:read", "checkpoints:read", "grades:read",
        "golden_samples:read",  # View standards; QM manages/publishes
        *_INSPECTION_WORK, "inspections:review", "review_queue:read",
        "reports:read", "reports:generate", "dashboard:read",
        "audit:read",  # View
        *_QI_READ, *_QI_MANAGE, "repeat_defect_warning:read",
        "gauges:read", "gauges:manage",
        "release_gate:read", "release_gate:release", "fpa_validity:manage",
        "containment:read", "containment:create", "containment:move",
        "containment:release",
        "ncr:read", "ncr:manage", "ncr:update_own", "ncr:verify",
        "patrol:read", "patrol:run", "patrol:skip",
        "changeover:read", "changeover:create", "changeover:clear",
        "sqm:read", "sqm:manage", "iqc:receive", "iqc:inspect",
        "iqc:release", "sqm:reports", "sqm:scar_manage", "ai:use",
        "dispatch:read", "dispatch:verify",  # scan gate; waiver QM only
        "skills:read", "skills:check", "skills:manage",  # certify; policy QM only
        "copq:read",  # view costs; QM configures
        "complaints:read", "complaints:manage",  # debit draft only; QM approves
        "iqc:release", "sqm:reports", "sqm:scar_manage",
        "molds:read", "molds:log_shots", "molds:manage", "ai:use",
        # no sqm:approve_vendor / scorecard_config / scar_close:
        # QE views vendor status + reports, QM decides/closes
    ]),
    "QUALITY_MANAGER": ("Quality Manager", [
        "users:read",  # View
        "machines:read", "parts:read",  # View; Admin manages
        "templates:read", "templates:manage", "templates:publish",
        "checkpoints:read", "grades:read", "grades:manage",
        "golden_samples:read", "golden_samples:manage",
        "qr_labels:read", "bulk_import:read",  # View; Admin manages
        *_INSPECTION_WORK, "inspections:review", "review_queue:read",
        "reports:read", "reports:generate", "dashboard:read",
        "audit:read", "settings:read",  # settings View
        *_QI_READ, *_QI_MANAGE, "repeat_defect_warning:read",
        "gauges:read", "gauges:manage",
        "release_gate:read", "release_gate:release", "fpa_validity:manage",
        "containment:read", "containment:create", "containment:move",
        "containment:release",
        "ncr:read", "ncr:manage", "ncr:update_own", "ncr:verify",
        "ncr:close",
        "patrol:read", "patrol:run", "patrol:skip", "patrol:config",
        "changeover:read", "changeover:create", "changeover:clear",
        "sqm:read", "sqm:manage", "sqm:approve_vendor", "iqc:receive",
        "iqc:inspect", "iqc:release", "sqm:reports",
        "sqm:scorecard_config", "sqm:scar_manage", "sqm:scar_close",
        "dispatch:read", "dispatch:verify", "dispatch:waive",
        "skills:read", "skills:check", "skills:manage",  # certify + policy
        "complaints:read", "complaints:manage", "debit_note:approve",
        "molds:read", "molds:log_shots", "molds:manage",
        "ai:use", "ai:admin",
        "copq:read", "copq:configure",  # QM owns cost master/rates
    ]),
    # Explicit list (never all-permissions): system administration +
    # view-only quality surfaces. No quality approval/create/submit,
    # no standards manage/publish, no QI manage/configure.
    "ADMINISTRATOR": ("Administrator", [
        "users:read", "users:manage",
        "machines:read", "machines:manage",
        "parts:read", "parts:manage",
        "templates:read", "checkpoints:read", "grades:read",
        "golden_samples:read",
        "qr_labels:read", "qr_labels:manage",
        "bulk_import:read", "bulk_import:manage",
        "inspections:read", "review_queue:read",  # View only
        "reports:read", "reports:generate", "dashboard:read",
        "audit:read",
        "settings:read", "settings:manage",
        "notifications:read_all",
        *_QI_READ, "repeat_defect_warning:read",  # QI View only
        "gauges:read", "gauges:manage",
        "release_gate:read",  # view-only: never release / validity manage
        "containment:read",  # view-only: never create/move/release/scrap
        "ncr:read",  # view-only: never manage/verify/close an NCR
        "patrol:read",  # view-only: never run/skip/configure patrol
        "changeover:read",  # view-only: never create/clear/block
        "sqm:read",  # view-only quality: never manage/approve/receive
        "sqm:reports",  # vendor reports view only; no config/SCAR close
        "dispatch:read",  # view-only: never verify/waive a shipment
        "skills:read",  # skill matrix view only; never certify/override/policy
        "complaints:read",  # view-only: never manage/approve debit notes
        "molds:read", "molds:manage",  # master data; no log/PM verify
        "ai:use", "ai:admin",  # AI index admin; still no quality approval
        "copq:read",  # view-only financial; never configure costs
    ]),
    # SQM Phase 1 store receiving: a lightweight dedicated role
    # (architecture supports it cleanly — roles are seeded data).
    # Creates GRN/lots only: no IQC decision, no vendor approval,
    # no inspection/dashboard access. parts:read is the operational
    # GRN-form part select only.
    "STORE_RECEIVER": ("Store Receiver", [
        "sqm:read", "iqc:receive", "iqc:release", "parts:read",  # release ACCEPTED only; never IQC
        "dispatch:read", "dispatch:verify",  # dock scan gate; never waive
        "ai:use",  # GRN/material corpus only (SQL prefilter)
    ]),
}
