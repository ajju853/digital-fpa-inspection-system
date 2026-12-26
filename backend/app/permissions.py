"""Permission registry (LLD §5.3) and seeded role mapping (PRD §5.3)."""

PERMISSIONS = [
    "users:read", "users:manage",
    "machines:read", "machines:manage",
    "parts:read", "parts:manage",
    "templates:read", "templates:manage", "templates:publish",
    "grades:manage",
    "inspections:create", "inspections:read", "inspections:update",
    "inspections:submit", "inspections:delete", "inspections:review",
    "photos:upload",
    "reports:read", "reports:generate",
    "dashboard:read", "audit:read",
    "settings:read", "settings:manage",
    # Advanced Quality Intelligence (repeat-defect alerts, machine health,
    # shift handover). Thresholds/bands/shift timings are configuration,
    # never invented factory limits — see docs/QUALITY-INTELLIGENCE.md.
    "quality_alerts:read", "quality_alerts:manage",
    "machine_health:read", "machine_health:manage",
    "shift_handover:read", "shift_handover:manage",
    "intelligence:configure",
    # Gauge Calibration Tracker: read for every role (select + status),
    # manage (register/renew/certificates/reports) QM + Administrator.
    "gauges:read", "gauges:manage",
]

ROLES = {
    "INSPECTOR": ("Inspector", [
        "machines:read", "parts:read",
        "inspections:create", "inspections:read", "inspections:update",
        "inspections:submit", "inspections:delete", "photos:upload",
        "reports:read",
        "quality_alerts:read", "machine_health:read", "shift_handover:read",
        "gauges:read",
    ]),
    "QUALITY_ENGINEER": ("Quality Engineer", [
        "machines:read", "parts:read", "parts:manage",
        "templates:read", "templates:manage", "grades:manage",
        "inspections:create", "inspections:read", "inspections:update",
        "inspections:submit", "inspections:delete", "inspections:review",
        "photos:upload", "reports:read", "reports:generate", "dashboard:read",
        "quality_alerts:read", "quality_alerts:manage",
        "machine_health:read", "machine_health:manage",
        "shift_handover:read", "shift_handover:manage",
        "gauges:read",
    ]),
    "QUALITY_MANAGER": ("Quality Manager", [
        "users:read", "machines:read", "machines:manage",
        "parts:read", "parts:manage",
        "templates:read", "templates:manage", "templates:publish", "grades:manage",
        "inspections:create", "inspections:read", "inspections:update",
        "inspections:submit", "inspections:delete", "inspections:review",
        "photos:upload", "reports:read", "reports:generate", "dashboard:read",
        "audit:read", "settings:read",
        "quality_alerts:read", "quality_alerts:manage",
        "machine_health:read", "machine_health:manage",
        "shift_handover:read", "shift_handover:manage",
        "intelligence:configure",
        "gauges:read", "gauges:manage",
    ]),
    # Separation of duties (PRD §5.3, QA-01): Administrator manages the
    # system but cannot approve/reject inspections — no inspections:review.
    "ADMINISTRATOR": ("Administrator",
                      [p for p in PERMISSIONS if p != "inspections:review"]),
}
