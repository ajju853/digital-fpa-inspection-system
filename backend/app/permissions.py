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
]

ROLES = {
    "INSPECTOR": ("Inspector", [
        "machines:read", "parts:read",
        "inspections:create", "inspections:read", "inspections:update",
        "inspections:submit", "inspections:delete", "photos:upload",
        "reports:read",
    ]),
    "QUALITY_ENGINEER": ("Quality Engineer", [
        "machines:read", "parts:read", "parts:manage",
        "templates:read", "templates:manage", "grades:manage",
        "inspections:create", "inspections:read", "inspections:update",
        "inspections:submit", "inspections:delete", "inspections:review",
        "photos:upload", "reports:read", "reports:generate", "dashboard:read",
    ]),
    "QUALITY_MANAGER": ("Quality Manager", [
        "users:read", "machines:read", "machines:manage",
        "parts:read", "parts:manage",
        "templates:read", "templates:manage", "templates:publish", "grades:manage",
        "inspections:create", "inspections:read", "inspections:update",
        "inspections:submit", "inspections:delete", "inspections:review",
        "photos:upload", "reports:read", "reports:generate", "dashboard:read",
        "audit:read", "settings:read",
    ]),
    "ADMINISTRATOR": ("Administrator", list(PERMISSIONS)),
}
