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
        "repeat_defect_warning:read",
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
    ]),
}
