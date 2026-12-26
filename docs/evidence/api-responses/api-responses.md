# Digital FPA — All API Real Responses
Captured: 2026-12-26 16:51:37 UTC · Total APIs: 109 · Success: 109 · Errors: 0
Method: backend run against an isolated seeded DEMO database (synthetic data, never production). Every endpoint called with realistic inputs from seeded data, authenticated per role (Administrator / Inspector / Quality Engineer / Quality Manager demo users). Tokens/passwords redacted. Long lists truncated to first 5 items with a note. Binary responses (PDF/image/Excel) recorded as content-type + size + SHA-256.

## Auth & Users

### POST /api/v1/auth/login
- Called: `POST /api/v1/auth/login` · Role: Public/no auth · Status: **200** · 1679.8 ms

Request:
```json
{
  "username": "inspector01",
  "password": "<redacted demo token>"
}
```

Real response:
```json
{
  "access_token": "<redacted demo token>",
  "token_type": "bearer",
  "expires_in": 900,
  "refresh_token": "<redacted demo token>",
  "user": {
    "id": "af7363d4-0176-4041-af9b-5069c8aad821",
    "username": "inspector01",
    "full_name": "Demo Inspector",
    "email": null,
    "employee_id": null,
    "is_active": true,
    "must_change_password": true,
    "roles": [
      "INSPECTOR"
    ],
    "permissions": [
      "inspections:create",
      "inspections:delete",
      "inspections:read",
      "inspections:submit",
      "inspections:update",
      "... truncated: 7 more items (total 12)"
    ]
  }
}
```

### POST /api/v1/auth/refresh
- Called: `POST /api/v1/auth/refresh` · Role: Public/no auth · Status: **200** · 289.5 ms

Request:
```json
{
  "refresh_token": "<redacted demo token>"
}
```

Real response:
```json
{
  "access_token": "<redacted demo token>",
  "token_type": "bearer",
  "expires_in": 900,
  "refresh_token": "<redacted demo token>",
  "user": {
    "id": "af7363d4-0176-4041-af9b-5069c8aad821",
    "username": "inspector01",
    "full_name": "Demo Inspector",
    "email": null,
    "employee_id": null,
    "is_active": true,
    "must_change_password": true,
    "roles": [
      "INSPECTOR"
    ],
    "permissions": [
      "inspections:create",
      "inspections:delete",
      "inspections:read",
      "inspections:submit",
      "inspections:update",
      "... truncated: 7 more items (total 12)"
    ]
  }
}
```

### GET /api/v1/auth/me
- Called: `GET /api/v1/auth/me` · Role: Inspector · Status: **200** · 106.7 ms

Request:
```json
(no body)
```

Real response:
```json
{
  "id": "af7363d4-0176-4041-af9b-5069c8aad821",
  "username": "inspector01",
  "full_name": "Demo Inspector",
  "email": null,
  "employee_id": null,
  "is_active": true,
  "must_change_password": true,
  "roles": [
    "INSPECTOR"
  ],
  "permissions": [
    "inspections:create",
    "inspections:delete",
    "inspections:read",
    "inspections:submit",
    "inspections:update",
    "... truncated: 7 more items (total 12)"
  ]
}
```

### GET /api/v1/users
- Called: `GET /api/v1/users?page=1&page_size=5` · Role: Administrator · Status: **200** · 392.0 ms

Request:
```json
(no body)
```

Real response:
```json
{
  "data": [
    {
      "id": "08ec1699-c043-41c1-9f1b-11d4b3730835",
      "username": "admin",
      "full_name": "Administrator",
      "email": null,
      "employee_id": null,
      "is_active": true,
      "must_change_password": true,
      "roles": [
        "ADMINISTRATOR"
      ],
      "permissions": [
        "audit:read",
        "dashboard:read",
        "grades:manage",
        "inspections:create",
        "inspections:delete",
        "... truncated: 24 more items (total 29)"
      ]
    },
    {
      "id": "af7363d4-0176-4041-af9b-5069c8aad821",
      "username": "inspector01",
      "full_name": "Demo Inspector",
      "email": null,
      "employee_id": null,
      "is_active": true,
      "must_change_password": true,
      "roles": [
        "INSPECTOR"
      ],
      "permissions": [
        "inspections:create",
        "inspections:delete",
        "inspections:read",
        "inspections:submit",
        "inspections:update",
        "... truncated: 7 more items (total 12)"
      ]
    },
    {
      "id": "5d617e18-8c76-4ee3-94b5-137b366b1695",
      "username": "qe01",
      "full_name": "Demo Quality Engineer",
      "email": null,
      "employee_id": null,
      "is_active": true,
      "must_change_password": true,
      "roles": [
        "QUALITY_ENGINEER"
      ],
      "permissions": [
        "dashboard:read",
        "grades:manage",
        "inspections:create",
        "inspections:delete",
        "inspections:read",
        "... truncated: 17 more items (total 22)"
      ]
    },
    {
      "id": "f1be5669-457c-4ded-897e-e93e1ec0ecf1",
      "username": "qm01",
      "full_name": "Demo Quality Manager",
      "email": null,
      "employee_id": null,
      "is_active": true,
      "must_change_password": true,
      "roles": [
        "QUALITY_MANAGER"
      ],
      "permissions": [
        "audit:read",
        "dashboard:read",
        "grades:manage",
        "inspections:create",
        "inspections:delete",
        "... truncated: 23 more items (total 28)"
      ]
    }
  ],
  "total": 4,
  "page": 1,
  "page_size": 5
}
```

### POST /api/v1/users
- Called: `POST /api/v1/users` · Role: Administrator · Status: **201** · 1505.3 ms

Request:
```json
{
  "username": "demo.capture.24ddcc",
  "full_name": "Demo Capture User",
  "password": "<redacted demo token>",
  "email": "capture.24ddcc@example.com",
  "employee_id": "EMP-24ddcc",
  "roles": [
    "INSPECTOR"
  ]
}
```

Real response:
```json
{
  "id": "629c783e-0273-4f4a-948d-2ce28c0e9711",
  "username": "demo.capture.24ddcc",
  "full_name": "Demo Capture User",
  "email": "capture.24ddcc@example.com",
  "employee_id": "EMP-24ddcc",
  "is_active": true,
  "must_change_password": true,
  "roles": [
    "INSPECTOR"
  ],
  "permissions": [
    "inspections:create",
    "inspections:delete",
    "inspections:read",
    "inspections:submit",
    "inspections:update",
    "... truncated: 7 more items (total 12)"
  ]
}
```

### GET /api/v1/users/{user_id}
- Called: `GET /api/v1/users/629c783e-0273-4f4a-948d-2ce28c0e9711` · Role: Administrator · Status: **200** · 305.6 ms

Request:
```json
(no body)
```

Real response:
```json
{
  "id": "629c783e-0273-4f4a-948d-2ce28c0e9711",
  "username": "demo.capture.24ddcc",
  "full_name": "Demo Capture User",
  "email": "capture.24ddcc@example.com",
  "employee_id": "EMP-24ddcc",
  "is_active": true,
  "must_change_password": true,
  "roles": [
    "INSPECTOR"
  ],
  "permissions": [
    "inspections:create",
    "inspections:delete",
    "inspections:read",
    "inspections:submit",
    "inspections:update",
    "... truncated: 7 more items (total 12)"
  ]
}
```

### PATCH /api/v1/users/{user_id}
- Called: `PATCH /api/v1/users/629c783e-0273-4f4a-948d-2ce28c0e9711` · Role: Administrator · Status: **200** · 194.8 ms

Request:
```json
{
  "full_name": "Demo Capture User (Updated)"
}
```

Real response:
```json
{
  "id": "629c783e-0273-4f4a-948d-2ce28c0e9711",
  "username": "demo.capture.24ddcc",
  "full_name": "Demo Capture User (Updated)",
  "email": "capture.24ddcc@example.com",
  "employee_id": "EMP-24ddcc",
  "is_active": true,
  "must_change_password": true,
  "roles": [
    "INSPECTOR"
  ],
  "permissions": [
    "inspections:create",
    "inspections:delete",
    "inspections:read",
    "inspections:submit",
    "inspections:update",
    "... truncated: 7 more items (total 12)"
  ]
}
```

### POST /api/v1/users/{user_id}/roles
- Called: `POST /api/v1/users/629c783e-0273-4f4a-948d-2ce28c0e9711/roles` · Role: Administrator · Status: **200** · 419.8 ms

Request:
```json
{
  "roles": [
    "INSPECTOR",
    "QUALITY_ENGINEER"
  ]
}
```

Real response:
```json
{
  "id": "629c783e-0273-4f4a-948d-2ce28c0e9711",
  "username": "demo.capture.24ddcc",
  "full_name": "Demo Capture User (Updated)",
  "email": "capture.24ddcc@example.com",
  "employee_id": "EMP-24ddcc",
  "is_active": true,
  "must_change_password": true,
  "roles": [
    "INSPECTOR",
    "QUALITY_ENGINEER"
  ],
  "permissions": [
    "dashboard:read",
    "grades:manage",
    "inspections:create",
    "inspections:delete",
    "inspections:read",
    "... truncated: 17 more items (total 22)"
  ]
}
```

### POST /api/v1/auth/change-password
- Called: `POST /api/v1/auth/change-password` · Role: Inspector (throwaway demo user) · Status: **200** · 2415.2 ms

Request:
```json
{
  "current_password": "<redacted demo token>",
  "new_password": "<redacted demo token>"
}
```

Real response:
```json
{
  "message": "Password changed; please log in again"
}
```

### POST /api/v1/users/{user_id}/deactivate
- Called: `POST /api/v1/users/629c783e-0273-4f4a-948d-2ce28c0e9711/deactivate` · Role: Administrator · Status: **200** · 88.9 ms

Request:
```json
{}
```

Real response:
```json
{
  "id": "629c783e-0273-4f4a-948d-2ce28c0e9711",
  "username": "demo.capture.24ddcc",
  "full_name": "Demo Capture User (Updated)",
  "email": "capture.24ddcc@example.com",
  "employee_id": "EMP-24ddcc",
  "is_active": false,
  "must_change_password": false,
  "roles": [
    "INSPECTOR",
    "QUALITY_ENGINEER"
  ],
  "permissions": [
    "dashboard:read",
    "grades:manage",
    "inspections:create",
    "inspections:delete",
    "inspections:read",
    "... truncated: 17 more items (total 22)"
  ]
}
```

### GET /api/v1/roles
- Called: `GET /api/v1/roles` · Role: Administrator · Status: **200** · 22.8 ms

Request:
```json
(no body)
```

Real response:
```json
[
  {
    "id": "54578529-d649-48f3-a1ba-b94ac7ccfc39",
    "code": "INSPECTOR",
    "name": "Inspector",
    "permissions": [
      "inspections:create",
      "inspections:delete",
      "inspections:read",
      "inspections:submit",
      "inspections:update",
      "... truncated: 7 more items (total 12)"
    ]
  },
  {
    "id": "73fcb779-7850-4553-9ca3-5e2c23ae516a",
    "code": "QUALITY_ENGINEER",
    "name": "Quality Engineer",
    "permissions": [
      "dashboard:read",
      "grades:manage",
      "inspections:create",
      "inspections:delete",
      "inspections:read",
      "... truncated: 17 more items (total 22)"
    ]
  },
  {
    "id": "5c3e8c9a-0b4e-4b0f-b5e1-7d76702db9ba",
    "code": "QUALITY_MANAGER",
    "name": "Quality Manager",
    "permissions": [
      "audit:read",
      "dashboard:read",
      "grades:manage",
      "inspections:create",
      "inspections:delete",
      "... truncated: 23 more items (total 28)"
    ]
  },
  {
    "id": "16535253-1ecb-4184-9da4-c220bb49b1c6",
    "code": "ADMINISTRATOR",
    "name": "Administrator",
    "permissions": [
      "audit:read",
      "dashboard:read",
      "grades:manage",
      "inspections:create",
      "inspections:delete",
      "... truncated: 24 more items (total 29)"
    ]
  }
]
```

### GET /api/v1/permissions
- Called: `GET /api/v1/permissions` · Role: Administrator · Status: **200** · 107.2 ms

Request:
```json
(no body)
```

Real response:
```json
[
  {
    "id": "cca6a2ba-4f96-4706-9d6c-52d3931c8b5e",
    "code": "audit:read",
    "description": "audit:read"
  },
  {
    "id": "b2632961-b8d6-4d46-904d-54b27738ae82",
    "code": "dashboard:read",
    "description": "dashboard:read"
  },
  {
    "id": "6ac1dc8c-f930-48a5-a8c1-8cc22756a786",
    "code": "grades:manage",
    "description": "grades:manage"
  },
  {
    "id": "7adb5207-9d20-44e2-ae92-5bd14a7a7262",
    "code": "inspections:create",
    "description": "inspections:create"
  },
  {
    "id": "73db50a6-7676-4c57-8541-1a38875b8355",
    "code": "inspections:delete",
    "description": "inspections:delete"
  },
  "... truncated: 25 more items (total 30)"
]
```

### POST /api/v1/auth/logout
- Called: `POST /api/v1/auth/logout` · Role: Inspector · Status: **200** · 269.7 ms

Request:
```json
{
  "refresh_token": "<redacted demo token>"
}
```

Real response:
```json
{
  "message": "Logged out"
}
```

## Master Data

### GET /api/v1/production-areas
- Called: `GET /api/v1/production-areas` · Role: Inspector · Status: **200** · 272.7 ms

Request:
```json
(no body)
```

Real response:
```json
[
  {
    "id": "f50102f1-6045-49d7-b44e-cb8cbb6b59f7",
    "code": "MOULDING",
    "name": "Moulding",
    "is_active": true,
    "sort_order": 0,
    "machine_count": 29
  },
  {
    "id": "ee20d641-e13e-48db-9682-a259132ccf43",
    "code": "ASSEMBLY_ONLINE",
    "name": "Assembly – Online Inspection",
    "is_active": true,
    "sort_order": 1,
    "machine_count": 7
  },
  {
    "id": "7d6e413b-fc4f-4bfb-8071-319f3256a04f",
    "code": "FIREWALL",
    "name": "Firewall Inspection",
    "is_active": true,
    "sort_order": 2,
    "machine_count": 5
  }
]
```

### GET /api/v1/machines
- Called: `GET /api/v1/machines?page=1&page_size=5` · Role: Inspector · Status: **200** · 402.7 ms

Request:
```json
(no body)
```

Real response:
```json
{
  "data": [
    {
      "id": "2124d72b-9085-41d6-8c32-2ce45cf353dc",
      "code": "ASM-01",
      "name": "ASM Machine 01 [PLANT TO CONFIRM NAME]",
      "description": null,
      "is_active": true,
      "version": 1,
      "area": {
        "id": "ee20d641-e13e-48db-9682-a259132ccf43",
        "code": "ASSEMBLY_ONLINE",
        "name": "Assembly – Online Inspection",
        "is_active": true,
        "sort_order": 1,
        "machine_count": 0
      },
      "area_name": "Assembly – Online Inspection",
      "qr_payload": null,
      "qr_id": null
    },
    {
      "id": "ea33144f-fd6a-430a-8af3-5b7178d10533",
      "code": "ASM-02",
      "name": "ASM Machine 02 [PLANT TO CONFIRM NAME]",
      "description": null,
      "is_active": true,
      "version": 1,
      "area": {
        "id": "ee20d641-e13e-48db-9682-a259132ccf43",
        "code": "ASSEMBLY_ONLINE",
        "name": "Assembly – Online Inspection",
        "is_active": true,
        "sort_order": 1,
        "machine_count": 0
      },
      "area_name": "Assembly – Online Inspection",
      "qr_payload": null,
      "qr_id": null
    },
    {
      "id": "328d648d-268e-4bd4-8ddb-af7c2f089f1d",
      "code": "ASM-03",
      "name": "ASM Machine 03 [PLANT TO CONFIRM NAME]",
      "description": null,
      "is_active": true,
      "version": 1,
      "area": {
        "id": "ee20d641-e13e-48db-9682-a259132ccf43",
        "code": "ASSEMBLY_ONLINE",
        "name": "Assembly – Online Inspection",
        "is_active": true,
        "sort_order": 1,
        "machine_count": 0
      },
      "area_name": "Assembly – Online Inspection",
      "qr_payload": null,
      "qr_id": null
    },
    {
      "id": "7eaaa802-73fe-4cf1-b5ee-7819f593e306",
      "code": "ASM-04",
      "name": "ASM Machine 04 [PLANT TO CONFIRM NAME]",
      "description": null,
      "is_active": true,
      "version": 1,
      "area": {
        "id": "ee20d641-e13e-48db-9682-a259132ccf43",
        "code": "ASSEMBLY_ONLINE",
        "name": "Assembly – Online Inspection",
        "is_active": true,
        "sort_order": 1,
        "machine_count": 0
      },
      "area_name": "Assembly – Online Inspection",
      "qr_payload": null,
      "qr_id": null
    },
    {
      "id": "0bae418c-96e7-453b-93e4-d077dc84aeef",
      "code": "ASM-05",
      "name": "ASM Machine 05 [PLANT TO CONFIRM NAME]",
      "description": null,
      "is_active": true,
      "version": 1,
      "area": {
        "id": "ee20d641-e13e-48db-9682-a259132ccf43",
        "code": "ASSEMBLY_ONLINE",
        "name": "Assembly – Online Inspection",
        "is_active": true,
        "sort_order": 1,
        "machine_count": 0
      },
      "area_name": "Assembly – Online Inspection",
      "qr_payload": null,
      "qr_id": null
    }
  ],
  "total": 41,
  "page": 1,
  "page_size": 5
}
```

### POST /api/v1/machines
- Called: `POST /api/v1/machines` · Role: Administrator · Status: **201** · 1002.3 ms

Request:
```json
{
  "area_id": "f50102f1-6045-49d7-b44e-cb8cbb6b59f7",
  "code": "DEMO-24DDCC",
  "name": "Demo Capture Machine",
  "description": "Throwaway machine created for API response capture"
}
```

Real response:
```json
{
  "id": "b8c5e67d-8e40-48a0-8108-f520f53af633",
  "code": "DEMO-24DDCC",
  "name": "Demo Capture Machine",
  "description": "Throwaway machine created for API response capture",
  "is_active": true,
  "version": 1,
  "area": {
    "id": "f50102f1-6045-49d7-b44e-cb8cbb6b59f7",
    "code": "MOULDING",
    "name": "Moulding",
    "is_active": true,
    "sort_order": 0,
    "machine_count": 0
  },
  "area_name": "Moulding",
  "qr_payload": "FPA1:26d3b674-6e24-423c-94d0-6785a6459570:6570",
  "qr_id": "39748fe5-0421-40ff-9fc7-6d47465760b7"
}
```

### GET /api/v1/machines/{machine_id}
- Called: `GET /api/v1/machines/b8c5e67d-8e40-48a0-8108-f520f53af633` · Role: Inspector · Status: **200** · 97.7 ms

Request:
```json
(no body)
```

Real response:
```json
{
  "id": "b8c5e67d-8e40-48a0-8108-f520f53af633",
  "code": "DEMO-24DDCC",
  "name": "Demo Capture Machine",
  "description": "Throwaway machine created for API response capture",
  "is_active": true,
  "version": 1,
  "area": {
    "id": "f50102f1-6045-49d7-b44e-cb8cbb6b59f7",
    "code": "MOULDING",
    "name": "Moulding",
    "is_active": true,
    "sort_order": 0,
    "machine_count": 0
  },
  "area_name": "Moulding",
  "qr_payload": null,
  "qr_id": null
}
```

### PATCH /api/v1/machines/{machine_id}
- Called: `PATCH /api/v1/machines/b8c5e67d-8e40-48a0-8108-f520f53af633` · Role: Administrator · Status: **200** · 115.3 ms

Request:
```json
{
  "description": "Updated during API capture"
}
```

Real response:
```json
{
  "id": "b8c5e67d-8e40-48a0-8108-f520f53af633",
  "code": "DEMO-24DDCC",
  "name": "Demo Capture Machine",
  "description": "Updated during API capture",
  "is_active": true,
  "version": 2,
  "area": {
    "id": "f50102f1-6045-49d7-b44e-cb8cbb6b59f7",
    "code": "MOULDING",
    "name": "Moulding",
    "is_active": true,
    "sort_order": 0,
    "machine_count": 0
  },
  "area_name": "Moulding",
  "qr_payload": "FPA1:26d3b674-6e24-423c-94d0-6785a6459570:6570",
  "qr_id": "39748fe5-0421-40ff-9fc7-6d47465760b7"
}
```

### POST /api/v1/machines/{machine_id}/qr-codes
- Called: `POST /api/v1/machines/b8c5e67d-8e40-48a0-8108-f520f53af633/qr-codes` · Role: Administrator · Status: **200** · 190.7 ms

Request:
```json
{}
```

Real response:
```json
{
  "id": "b8c5e67d-8e40-48a0-8108-f520f53af633",
  "code": "DEMO-24DDCC",
  "name": "Demo Capture Machine",
  "description": "Updated during API capture",
  "is_active": true,
  "version": 2,
  "area": {
    "id": "f50102f1-6045-49d7-b44e-cb8cbb6b59f7",
    "code": "MOULDING",
    "name": "Moulding",
    "is_active": true,
    "sort_order": 0,
    "machine_count": 0
  },
  "area_name": "Moulding",
  "qr_payload": "FPA1:13dcdab4-b534-4696-b8f0-f243a3e00480:6643",
  "qr_id": "949872a9-4226-4f34-a023-317ebd581456"
}
```

### POST /api/v1/machines/{machine_id}/qr-codes/{qr_id}/revoke
- Called: `POST /api/v1/machines/b8c5e67d-8e40-48a0-8108-f520f53af633/qr-codes/949872a9-4226-4f34-a023-317ebd581456/revoke` · Role: Administrator · Status: **200** · 124.6 ms

Request:
```json
{}
```

Real response:
```json
{
  "message": "QR code revoked"
}
```

### POST /api/v1/machines/qr/validate
- Called: `POST /api/v1/machines/qr/validate` · Role: Inspector · Status: **200** · 289.0 ms

Request:
```json
{
  "qr_payload": "FPA1:0190d994-17c4-44e8-83f1-bb340cedb542:3650"
}
```

Real response:
```json
{
  "machine": {
    "id": "186cedb8-8b43-43a7-8ae7-ae218a171eed",
    "code": "MLD-01",
    "name": "MLD Machine 01 [PLANT TO CONFIRM NAME]",
    "description": null,
    "is_active": true,
    "version": 1,
    "area": {
      "id": "f50102f1-6045-49d7-b44e-cb8cbb6b59f7",
      "code": "MOULDING",
      "name": "Moulding",
      "is_active": true,
      "sort_order": 0,
      "machine_count": 0
    },
    "area_name": "Moulding",
    "qr_payload": null,
    "qr_id": null
  },
  "applicable_template": {
    "template_id": "02b1d320-7a6b-4a8c-9043-b2e8f7dddd30",
    "template_version_id": "1ff99e5f-caa0-4c89-b30e-f9e2ea33b759",
    "version_number": 1
  },
  "last_inspection": null
}
```

### GET /api/v1/machines/{machine_id}/qr-label.pdf
- Called: `GET /api/v1/machines/186cedb8-8b43-43a7-8ae7-ae218a171eed/qr-label.pdf` · Role: Administrator · Status: **200** · 189.1 ms

Request:
```json
(no body)
```

Real response:
```json
{
  "_binary_response": true,
  "content_type": "application/pdf",
  "size_bytes": 1884,
  "sha256": "92c0d536af7ad14a308f87ab3098dcabbf89779d897050aa1dfc15b434fbc4a9",
  "first_bytes_hex": "255044462d312e330a25938c8b9e2052"
}
```

### DELETE /api/v1/machines/{machine_id}
- Called: `DELETE /api/v1/machines/b8c5e67d-8e40-48a0-8108-f520f53af633` · Role: Administrator · Status: **200** · 108.8 ms

Request:
```json
(no body)
```

Real response:
```json
{
  "message": "Machine deactivated (soft delete; history preserved)"
}
```

### GET /api/v1/parts
- Called: `GET /api/v1/parts?page=1&page_size=5` · Role: Inspector · Status: **200** · 90.4 ms

Request:
```json
(no body)
```

Real response:
```json
{
  "data": [],
  "total": 0,
  "page": 1,
  "page_size": 5
}
```

### POST /api/v1/parts
- Called: `POST /api/v1/parts` · Role: Quality Manager · Status: **201** · 195.4 ms

Request:
```json
{
  "part_number": "PN-CAP-24DDCC",
  "name": "Demo Capture Bracket",
  "description": "Throwaway part for API capture",
  "revision_code": "A"
}
```

Real response:
```json
{
  "id": "331aefa4-b549-480a-a6fa-f90cc76244e8",
  "part_number": "PN-CAP-24DDCC",
  "name": "Demo Capture Bracket",
  "description": "Throwaway part for API capture",
  "is_active": true,
  "version": 1,
  "revisions": [
    {
      "id": "f3f578bd-66d4-4b9f-9204-4cb98229fe78",
      "revision_code": "A",
      "is_current": true
    }
  ]
}
```

### PATCH /api/v1/parts/{part_id}
- Called: `PATCH /api/v1/parts/331aefa4-b549-480a-a6fa-f90cc76244e8` · Role: Quality Manager · Status: **200** · 91.0 ms

Request:
```json
{
  "description": "Updated during API capture"
}
```

Real response:
```json
{
  "id": "331aefa4-b549-480a-a6fa-f90cc76244e8",
  "part_number": "PN-CAP-24DDCC",
  "name": "Demo Capture Bracket",
  "description": "Updated during API capture",
  "is_active": true,
  "version": 2,
  "revisions": [
    {
      "id": "f3f578bd-66d4-4b9f-9204-4cb98229fe78",
      "revision_code": "A",
      "is_current": true
    }
  ]
}
```

### POST /api/v1/parts/{part_id}/revisions
- Called: `POST /api/v1/parts/331aefa4-b549-480a-a6fa-f90cc76244e8/revisions` · Role: Quality Manager · Status: **201** · 129.2 ms

Request:
```json
{
  "revision_code": "B",
  "make_current": true,
  "notes": "Demo revision for API capture"
}
```

Real response:
```json
{
  "id": "331aefa4-b549-480a-a6fa-f90cc76244e8",
  "part_number": "PN-CAP-24DDCC",
  "name": "Demo Capture Bracket",
  "description": "Updated during API capture",
  "is_active": true,
  "version": 2,
  "revisions": [
    {
      "id": "f3f578bd-66d4-4b9f-9204-4cb98229fe78",
      "revision_code": "A",
      "is_current": false
    },
    {
      "id": "b918159d-5724-451a-8ec9-3f6c927f2879",
      "revision_code": "B",
      "is_current": true
    }
  ]
}
```

## Templates & Checkpoints

### GET /api/v1/inspection-templates
- Called: `GET /api/v1/inspection-templates` · Role: Quality Engineer · Status: **200** · 176.4 ms

Request:
```json
(no body)
```

Real response:
```json
[
  {
    "id": "02b1d320-7a6b-4a8c-9043-b2e8f7dddd30",
    "code": "GLOBAL-FPA",
    "name": "Global FPA Template",
    "description": "Default template; Quality configures checkpoints and rules",
    "area_id": null,
    "part_id": null,
    "is_active": true,
    "published_version": {
      "id": "1ff99e5f-caa0-4c89-b30e-f9e2ea33b759",
      "template_id": "02b1d320-7a6b-4a8c-9043-b2e8f7dddd30",
      "version_number": 1,
      "status": "PUBLISHED",
      "rule_set": {
        "ng_policy": "REVIEW",
        "grade_policy": {
          "A": "REVIEW",
          "B": "REVIEW",
          "C": "REVIEW"
        },
        "barcode_policy": {
          "invalid_format": "BLOCK",
          "duplicate": "WARN"
        },
        "required_photo_policy": "BLOCK",
        "auto_close_approved": false,
        "rules_configured": false
      },
      "rule_set_version": 1,
      "change_note": "Seeded: manual-review rules until Quality configures",
      "checkpoints": [
        {
          "id": "4505b14a-7d08-484a-be99-ec22c2b53db4",
          "checkpoint_id": "8e666a24-c7d4-42d6-a03a-6f23033774a3",
          "code": "CP-01",
          "label": "Checkpoint CP-01 [QE TO CONFIGURE]",
          "instruction": null,
          "acceptance_criteria": null,
          "result_type": "PASS_FAIL",
          "is_required": true,
          "is_enabled": false,
          "sort_order": 1,
          "numeric_min": null,
          "numeric_max": null,
          "unit": null,
          "select_options": null,
          "ng_values": [
            "NG"
          ],
          "photo_required": false,
          "config": {}
        },
        {
          "id": "58835c0b-db0a-4e97-897c-50133b3bc496",
          "checkpoint_id": "86485447-1dbf-4129-a907-737769985883",
          "code": "CP-02",
          "label": "Checkpoint CP-02 [QE TO CONFIGURE]",
          "instruction": null,
          "acceptance_criteria": null,
          "result_type": "PASS_FAIL",
          "is_required": true,
          "is_enabled": false,
          "sort_order": 2,
          "numeric_min": null,
          "numeric_max": null,
          "unit": null,
          "select_options": null,
          "ng_values": [
            "NG"
          ],
          "photo_required": false,
          "config": {}
        },
        {
          "id": "4a94b44a-e84b-424e-9bbf-18c0f2da887a",
          "checkpoint_id": "784fec2a-1e4c-4806-bc1d-8ea7074f0e69",
          "code": "CP-03",
          "label": "Checkpoint CP-03 [QE TO CONFIGURE]",
          "instruction": null,
          "acceptance_criteria": null,
          "result_type": "PASS_FAIL",
          "is_required": true,
          "is_enabled": false,
          "sort_order": 3,
          "numeric_min": null,
          "numeric_max": null,
          "unit": null,
          "select_options": null,
          "ng_values": [
            "NG"
          ],
          "photo_required": false,
          "config": {}
        },
        {
          "id": "7aab2f88-ae69-4bdf-9496-411d3d2a9d1e",
          "checkpoint_id": "fe018e50-a261-43ef-a3a9-8c6066ac8322",
          "code": "CP-04",
          "label": "Checkpoint CP-04 [QE TO CONFIGURE]",
          "instruction": null,
          "acceptance_criteria": null,
          "result_type": "PASS_FAIL",
          "is_required": true,
          "is_enabled": false,
          "sort_order": 4,
          "numeric_min": null,
          "numeric_max": null,
          "unit": null,
          "select_options": null,
          "ng_values": [
            "NG"
          ],
          "photo_required": false,
          "config": {}
        },
        {
          "id": "32675045-6f4a-4290-af21-2b9eeddd3d16",
          "checkpoint_id": "ed318f18-51c3-4d4d-9686-ddf8a055a862",
          "code": "CP-05",
          "label": "Checkpoint CP-05 [QE TO CONFIGURE]",
          "instruction": null,
          "acceptance_criteria": null,
          "result_type": "PASS_FAIL",
          "is_required": true,
          "is_enabled": false,
          "sort_order": 5,
          "numeric_min": null,
          "numeric_max": null,
          "unit": null,
          "select_options": null,
          "ng_values": [
            "NG"
          ],
          "photo_required": false,
          "config": {}
        },
        "... truncated: 15 more items (total 20)"
      ]
    }
  }
]
```

### POST /api/v1/inspection-templates
- Called: `POST /api/v1/inspection-templates` · Role: Quality Manager · Status: **201** · 17.3 ms

Request:
```json
{
  "code": "CAP-24DDCC",
  "name": "Demo Capture Template",
  "description": "Throwaway template for API capture",
  "area_id": "f50102f1-6045-49d7-b44e-cb8cbb6b59f7"
}
```

Real response:
```json
{
  "id": "fc6f3426-f3a3-46f0-9490-30316d40c2ff",
  "code": "CAP-24DDCC",
  "name": "Demo Capture Template",
  "description": "Throwaway template for API capture",
  "area_id": "f50102f1-6045-49d7-b44e-cb8cbb6b59f7",
  "part_id": null,
  "is_active": true,
  "published_version": null
}
```

### GET /api/v1/inspection-templates/{template_id}/versions
- Called: `GET /api/v1/inspection-templates/fc6f3426-f3a3-46f0-9490-30316d40c2ff/versions` · Role: Quality Engineer · Status: **200** · 75.4 ms

Request:
```json
(no body)
```

Real response:
```json
[]
```

### POST /api/v1/inspection-templates/{template_id}/versions
- Called: `POST /api/v1/inspection-templates/fc6f3426-f3a3-46f0-9490-30316d40c2ff/versions` · Role: Quality Manager · Status: **201** · 25.7 ms

Request:
```json
{}
```

Real response:
```json
{
  "id": "c8e2d66f-4e99-40f6-be6a-abf60da37b27",
  "template_id": "fc6f3426-f3a3-46f0-9490-30316d40c2ff",
  "version_number": 1,
  "status": "DRAFT",
  "rule_set": {
    "ng_policy": "REVIEW",
    "grade_policy": {
      "A": "REVIEW",
      "B": "REVIEW",
      "C": "REVIEW"
    },
    "barcode_policy": {
      "invalid_format": "BLOCK",
      "duplicate": "WARN"
    },
    "required_photo_policy": "BLOCK",
    "auto_close_approved": false,
    "rules_configured": false
  },
  "rule_set_version": 1,
  "change_note": null,
  "checkpoints": []
}
```

### GET /api/v1/template-versions/{version_id}
- Called: `GET /api/v1/template-versions/c8e2d66f-4e99-40f6-be6a-abf60da37b27` · Role: Quality Engineer · Status: **200** · 93.6 ms

Request:
```json
(no body)
```

Real response:
```json
{
  "id": "c8e2d66f-4e99-40f6-be6a-abf60da37b27",
  "template_id": "fc6f3426-f3a3-46f0-9490-30316d40c2ff",
  "version_number": 1,
  "status": "DRAFT",
  "rule_set": {
    "ng_policy": "REVIEW",
    "grade_policy": {
      "A": "REVIEW",
      "B": "REVIEW",
      "C": "REVIEW"
    },
    "barcode_policy": {
      "invalid_format": "BLOCK",
      "duplicate": "WARN"
    },
    "required_photo_policy": "BLOCK",
    "auto_close_approved": false,
    "rules_configured": false
  },
  "rule_set_version": 1,
  "change_note": null,
  "checkpoints": []
}
```

### PATCH /api/v1/template-versions/{version_id}
- Called: `PATCH /api/v1/template-versions/c8e2d66f-4e99-40f6-be6a-abf60da37b27` · Role: Quality Manager · Status: **200** · 91.4 ms

Request:
```json
{
  "change_note": "Demo capture version"
}
```

Real response:
```json
{
  "id": "c8e2d66f-4e99-40f6-be6a-abf60da37b27",
  "template_id": "fc6f3426-f3a3-46f0-9490-30316d40c2ff",
  "version_number": 1,
  "status": "DRAFT",
  "rule_set": {
    "ng_policy": "REVIEW",
    "grade_policy": {
      "A": "REVIEW",
      "B": "REVIEW",
      "C": "REVIEW"
    },
    "barcode_policy": {
      "invalid_format": "BLOCK",
      "duplicate": "WARN"
    },
    "required_photo_policy": "BLOCK",
    "auto_close_approved": false,
    "rules_configured": false
  },
  "rule_set_version": 1,
  "change_note": "Demo capture version",
  "checkpoints": []
}
```

### GET /api/v1/checkpoints
- Called: `GET /api/v1/checkpoints` · Role: Quality Engineer · Status: **200** · 93.7 ms

Request:
```json
(no body)
```

Real response:
```json
[
  {
    "id": "8e666a24-c7d4-42d6-a03a-6f23033774a3",
    "code": "CP-01",
    "is_active": true
  },
  {
    "id": "86485447-1dbf-4129-a907-737769985883",
    "code": "CP-02",
    "is_active": true
  },
  {
    "id": "784fec2a-1e4c-4806-bc1d-8ea7074f0e69",
    "code": "CP-03",
    "is_active": true
  },
  {
    "id": "fe018e50-a261-43ef-a3a9-8c6066ac8322",
    "code": "CP-04",
    "is_active": true
  },
  {
    "id": "ed318f18-51c3-4d4d-9686-ddf8a055a862",
    "code": "CP-05",
    "is_active": true
  },
  "... truncated: 15 more items (total 20)"
]
```

### PUT /api/v1/template-versions/{version_id}/checkpoints
- Called: `PUT /api/v1/template-versions/c8e2d66f-4e99-40f6-be6a-abf60da37b27/checkpoints` · Role: Quality Manager · Status: **200** · 220.6 ms

Request:
```json
{
  "checkpoints": [
    {
      "checkpoint_id": "8e666a24-c7d4-42d6-a03a-6f23033774a3",
      "label": "DEMO/UNAPPROVED Checkpoint 01",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 1
    },
    {
      "checkpoint_id": "86485447-1dbf-4129-a907-737769985883",
      "label": "DEMO/UNAPPROVED Checkpoint 02",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 2
    },
    {
      "checkpoint_id": "784fec2a-1e4c-4806-bc1d-8ea7074f0e69",
      "label": "DEMO/UNAPPROVED Checkpoint 03",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 3
    },
    {
      "checkpoint_id": "fe018e50-a261-43ef-a3a9-8c6066ac8322",
      "label": "DEMO/UNAPPROVED Checkpoint 04",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 4
    },
    {
      "checkpoint_id": "ed318f18-51c3-4d4d-9686-ddf8a055a862",
      "label": "DEMO/UNAPPROVED Checkpoint 05",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 5
    },
    {
      "checkpoint_id": "baba74d6-d4d2-46c0-a044-f812ebd796e9",
      "label": "DEMO/UNAPPROVED Checkpoint 06",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 6
    },
    {
      "checkpoint_id": "4391a71b-5425-4f98-9832-efd89a81070b",
      "label": "DEMO/UNAPPROVED Checkpoint 07",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 7
    },
    {
      "checkpoint_id": "9028a885-3a47-4995-8fbf-eaba6ff5bbbd",
      "label": "DEMO/UNAPPROVED Checkpoint 08",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 8
    },
    {
      "checkpoint_id": "155386bc-6953-4b98-bbd3-2f50158828ce",
      "label": "DEMO/UNAPPROVED Checkpoint 09",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 9
    },
    {
      "checkpoint_id": "3f19c930-2628-4d3b-83f2-ec139eda8175",
      "label": "DEMO/UNAPPROVED Checkpoint 10",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 10
    },
    {
      "checkpoint_id": "fa23f8bf-c769-4d75-bc51-890548252114",
      "label": "DEMO/UNAPPROVED Checkpoint 11",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 11
    },
    {
      "checkpoint_id": "90bdd515-685e-4ecb-b164-972d79d93bb5",
      "label": "DEMO/UNAPPROVED Checkpoint 12",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 12
    },
    {
      "checkpoint_id": "4ec68af9-c203-4555-8b4e-27a4cabb99dd",
      "label": "DEMO/UNAPPROVED Checkpoint 13",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 13
    },
    {
      "checkpoint_id": "388e38d4-be8b-4721-84de-9be02d683521",
      "label": "DEMO/UNAPPROVED Checkpoint 14",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 14
    },
    {
      "checkpoint_id": "dd49437b-44b8-4513-bb93-a49b8f8cb191",
      "label": "DEMO/UNAPPROVED Checkpoint 15",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 15
    },
    {
      "checkpoint_id": "265d6bf5-780b-494f-92a0-efbd95c273b7",
      "label": "DEMO/UNAPPROVED Checkpoint 16",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 16
    },
    {
      "checkpoint_id": "b3075b19-3a25-4b2d-a482-28b7faf44254",
      "label": "DEMO/UNAPPROVED Checkpoint 17",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 17
    },
    {
      "checkpoint_id": "53bdc30a-1ae8-4e7a-bdd1-042a6b5b0c1d",
      "label": "DEMO/UNAPPROVED Checkpoint 18",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 18
    },
    {
      "checkpoint_id": "41330d91-e4cb-440f-9432-7a7ff18d2fc5",
      "label": "DEMO/UNAPPROVED Checkpoint 19",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 19
    },
    {
      "checkpoint_id": "03497aec-4cdb-4ecb-9b9a-ebe2875e6256",
      "label": "DEMO/UNAPPROVED Checkpoint 20",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 20
    }
  ]
}
```

Real response:
```json
{
  "id": "c8e2d66f-4e99-40f6-be6a-abf60da37b27",
  "template_id": "fc6f3426-f3a3-46f0-9490-30316d40c2ff",
  "version_number": 1,
  "status": "DRAFT",
  "rule_set": {
    "ng_policy": "REVIEW",
    "grade_policy": {
      "A": "REVIEW",
      "B": "REVIEW",
      "C": "REVIEW"
    },
    "barcode_policy": {
      "invalid_format": "BLOCK",
      "duplicate": "WARN"
    },
    "required_photo_policy": "BLOCK",
    "auto_close_approved": false,
    "rules_configured": false
  },
  "rule_set_version": 1,
  "change_note": "Demo capture version",
  "checkpoints": [
    {
      "id": "798a300f-a1e6-4916-a0f3-fc7ffb2ca9c0",
      "checkpoint_id": "8e666a24-c7d4-42d6-a03a-6f23033774a3",
      "code": "CP-01",
      "label": "DEMO/UNAPPROVED Checkpoint 01",
      "instruction": null,
      "acceptance_criteria": null,
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 1,
      "numeric_min": null,
      "numeric_max": null,
      "unit": null,
      "select_options": null,
      "ng_values": null,
      "photo_required": false,
      "config": {}
    },
    {
      "id": "8fb620a1-e4d3-4e46-8f0b-dfe472ca99e1",
      "checkpoint_id": "86485447-1dbf-4129-a907-737769985883",
      "code": "CP-02",
      "label": "DEMO/UNAPPROVED Checkpoint 02",
      "instruction": null,
      "acceptance_criteria": null,
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 2,
      "numeric_min": null,
      "numeric_max": null,
      "unit": null,
      "select_options": null,
      "ng_values": null,
      "photo_required": false,
      "config": {}
    },
    {
      "id": "5efec93d-48f6-4eaa-a254-4db6bc0d211b",
      "checkpoint_id": "784fec2a-1e4c-4806-bc1d-8ea7074f0e69",
      "code": "CP-03",
      "label": "DEMO/UNAPPROVED Checkpoint 03",
      "instruction": null,
      "acceptance_criteria": null,
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 3,
      "numeric_min": null,
      "numeric_max": null,
      "unit": null,
      "select_options": null,
      "ng_values": null,
      "photo_required": false,
      "config": {}
    },
    {
      "id": "5ff5659e-ef0e-4d2d-8607-46b5b31ff0a4",
      "checkpoint_id": "fe018e50-a261-43ef-a3a9-8c6066ac8322",
      "code": "CP-04",
      "label": "DEMO/UNAPPROVED Checkpoint 04",
      "instruction": null,
      "acceptance_criteria": null,
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 4,
      "numeric_min": null,
      "numeric_max": null,
      "unit": null,
      "select_options": null,
      "ng_values": null,
      "photo_required": false,
      "config": {}
    },
    {
      "id": "adc798d5-905f-47c1-b2ea-c5df942529fb",
      "checkpoint_id": "ed318f18-51c3-4d4d-9686-ddf8a055a862",
      "code": "CP-05",
      "label": "DEMO/UNAPPROVED Checkpoint 05",
      "instruction": null,
      "acceptance_criteria": null,
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 5,
      "numeric_min": null,
      "numeric_max": null,
      "unit": null,
      "select_options": null,
      "ng_values": null,
      "photo_required": false,
      "config": {}
    },
    "... truncated: 15 more items (total 20)"
  ]
}
```

### POST /api/v1/template-versions/{version_id}/publish
- Called: `POST /api/v1/template-versions/c8e2d66f-4e99-40f6-be6a-abf60da37b27/publish` · Role: Quality Manager · Status: **200** · 194.8 ms

Request:
```json
{}
```

Real response:
```json
{
  "id": "c8e2d66f-4e99-40f6-be6a-abf60da37b27",
  "template_id": "fc6f3426-f3a3-46f0-9490-30316d40c2ff",
  "version_number": 1,
  "status": "PUBLISHED",
  "rule_set": {
    "ng_policy": "REVIEW",
    "grade_policy": {
      "A": "REVIEW",
      "B": "REVIEW",
      "C": "REVIEW"
    },
    "barcode_policy": {
      "invalid_format": "BLOCK",
      "duplicate": "WARN"
    },
    "required_photo_policy": "BLOCK",
    "auto_close_approved": false,
    "rules_configured": false
  },
  "rule_set_version": 1,
  "change_note": "Demo capture version",
  "checkpoints": [
    {
      "id": "798a300f-a1e6-4916-a0f3-fc7ffb2ca9c0",
      "checkpoint_id": "8e666a24-c7d4-42d6-a03a-6f23033774a3",
      "code": "CP-01",
      "label": "DEMO/UNAPPROVED Checkpoint 01",
      "instruction": null,
      "acceptance_criteria": null,
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 1,
      "numeric_min": null,
      "numeric_max": null,
      "unit": null,
      "select_options": null,
      "ng_values": null,
      "photo_required": false,
      "config": {}
    },
    {
      "id": "8fb620a1-e4d3-4e46-8f0b-dfe472ca99e1",
      "checkpoint_id": "86485447-1dbf-4129-a907-737769985883",
      "code": "CP-02",
      "label": "DEMO/UNAPPROVED Checkpoint 02",
      "instruction": null,
      "acceptance_criteria": null,
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 2,
      "numeric_min": null,
      "numeric_max": null,
      "unit": null,
      "select_options": null,
      "ng_values": null,
      "photo_required": false,
      "config": {}
    },
    {
      "id": "5efec93d-48f6-4eaa-a254-4db6bc0d211b",
      "checkpoint_id": "784fec2a-1e4c-4806-bc1d-8ea7074f0e69",
      "code": "CP-03",
      "label": "DEMO/UNAPPROVED Checkpoint 03",
      "instruction": null,
      "acceptance_criteria": null,
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 3,
      "numeric_min": null,
      "numeric_max": null,
      "unit": null,
      "select_options": null,
      "ng_values": null,
      "photo_required": false,
      "config": {}
    },
    {
      "id": "5ff5659e-ef0e-4d2d-8607-46b5b31ff0a4",
      "checkpoint_id": "fe018e50-a261-43ef-a3a9-8c6066ac8322",
      "code": "CP-04",
      "label": "DEMO/UNAPPROVED Checkpoint 04",
      "instruction": null,
      "acceptance_criteria": null,
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 4,
      "numeric_min": null,
      "numeric_max": null,
      "unit": null,
      "select_options": null,
      "ng_values": null,
      "photo_required": false,
      "config": {}
    },
    {
      "id": "adc798d5-905f-47c1-b2ea-c5df942529fb",
      "checkpoint_id": "ed318f18-51c3-4d4d-9686-ddf8a055a862",
      "code": "CP-05",
      "label": "DEMO/UNAPPROVED Checkpoint 05",
      "instruction": null,
      "acceptance_criteria": null,
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 5,
      "numeric_min": null,
      "numeric_max": null,
      "unit": null,
      "select_options": null,
      "ng_values": null,
      "photo_required": false,
      "config": {}
    },
    "... truncated: 15 more items (total 20)"
  ]
}
```

### POST /api/v1/template-versions/{version_id}/retire
- Called: `POST /api/v1/template-versions/c8e2d66f-4e99-40f6-be6a-abf60da37b27/retire` · Role: Quality Manager · Status: **200** · 185.7 ms

Request:
```json
{}
```

Real response:
```json
{
  "id": "c8e2d66f-4e99-40f6-be6a-abf60da37b27",
  "template_id": "fc6f3426-f3a3-46f0-9490-30316d40c2ff",
  "version_number": 1,
  "status": "RETIRED",
  "rule_set": {
    "ng_policy": "REVIEW",
    "grade_policy": {
      "A": "REVIEW",
      "B": "REVIEW",
      "C": "REVIEW"
    },
    "barcode_policy": {
      "invalid_format": "BLOCK",
      "duplicate": "WARN"
    },
    "required_photo_policy": "BLOCK",
    "auto_close_approved": false,
    "rules_configured": false
  },
  "rule_set_version": 1,
  "change_note": "Demo capture version",
  "checkpoints": [
    {
      "id": "798a300f-a1e6-4916-a0f3-fc7ffb2ca9c0",
      "checkpoint_id": "8e666a24-c7d4-42d6-a03a-6f23033774a3",
      "code": "CP-01",
      "label": "DEMO/UNAPPROVED Checkpoint 01",
      "instruction": null,
      "acceptance_criteria": null,
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 1,
      "numeric_min": null,
      "numeric_max": null,
      "unit": null,
      "select_options": null,
      "ng_values": null,
      "photo_required": false,
      "config": {}
    },
    {
      "id": "8fb620a1-e4d3-4e46-8f0b-dfe472ca99e1",
      "checkpoint_id": "86485447-1dbf-4129-a907-737769985883",
      "code": "CP-02",
      "label": "DEMO/UNAPPROVED Checkpoint 02",
      "instruction": null,
      "acceptance_criteria": null,
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 2,
      "numeric_min": null,
      "numeric_max": null,
      "unit": null,
      "select_options": null,
      "ng_values": null,
      "photo_required": false,
      "config": {}
    },
    {
      "id": "5efec93d-48f6-4eaa-a254-4db6bc0d211b",
      "checkpoint_id": "784fec2a-1e4c-4806-bc1d-8ea7074f0e69",
      "code": "CP-03",
      "label": "DEMO/UNAPPROVED Checkpoint 03",
      "instruction": null,
      "acceptance_criteria": null,
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 3,
      "numeric_min": null,
      "numeric_max": null,
      "unit": null,
      "select_options": null,
      "ng_values": null,
      "photo_required": false,
      "config": {}
    },
    {
      "id": "5ff5659e-ef0e-4d2d-8607-46b5b31ff0a4",
      "checkpoint_id": "fe018e50-a261-43ef-a3a9-8c6066ac8322",
      "code": "CP-04",
      "label": "DEMO/UNAPPROVED Checkpoint 04",
      "instruction": null,
      "acceptance_criteria": null,
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 4,
      "numeric_min": null,
      "numeric_max": null,
      "unit": null,
      "select_options": null,
      "ng_values": null,
      "photo_required": false,
      "config": {}
    },
    {
      "id": "adc798d5-905f-47c1-b2ea-c5df942529fb",
      "checkpoint_id": "ed318f18-51c3-4d4d-9686-ddf8a055a862",
      "code": "CP-05",
      "label": "DEMO/UNAPPROVED Checkpoint 05",
      "instruction": null,
      "acceptance_criteria": null,
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 5,
      "numeric_min": null,
      "numeric_max": null,
      "unit": null,
      "select_options": null,
      "ng_values": null,
      "photo_required": false,
      "config": {}
    },
    "... truncated: 15 more items (total 20)"
  ]
}
```

### GET /api/v1/surface-grades
- Called: `GET /api/v1/surface-grades` · Role: Inspector · Status: **200** · 108.0 ms

Request:
```json
(no body)
```

Real response:
```json
[
  {
    "id": "f972511a-d732-4b48-9ed7-23daa58181c6",
    "code": "A",
    "label": "Grade A",
    "description": null,
    "sort_order": 0,
    "is_active": true,
    "reference_photos": []
  },
  {
    "id": "1bf72e04-38e4-4e39-89da-1aca0c54b855",
    "code": "B",
    "label": "Grade B",
    "description": null,
    "sort_order": 1,
    "is_active": true,
    "reference_photos": []
  },
  {
    "id": "f8f11f01-dd9a-4239-8fad-4d87e3190f6c",
    "code": "C",
    "label": "Grade C",
    "description": null,
    "sort_order": 2,
    "is_active": true,
    "reference_photos": []
  }
]
```

### PATCH /api/v1/surface-grades/{grade_id}
- Called: `PATCH /api/v1/surface-grades/f972511a-d732-4b48-9ed7-23daa58181c6` · Role: Quality Manager · Status: **200** · 101.4 ms

Request:
```json
{
  "description": "Grade A reference (demo)"
}
```

Real response:
```json
{
  "id": "f972511a-d732-4b48-9ed7-23daa58181c6",
  "code": "A",
  "label": "Grade A",
  "description": "Grade A reference (demo)",
  "sort_order": 0,
  "is_active": true,
  "reference_photos": []
}
```

### POST /api/v1/surface-grades/{grade_id}/reference-photos
- Called: `POST /api/v1/surface-grades/f972511a-d732-4b48-9ed7-23daa58181c6/reference-photos` · Role: Quality Manager · Status: **201** · 81.4 ms

Request:
```json
{
  "_multipart_file": [
    "file"
  ],
  "filename": "demo-reference.png",
  "content_type": "image/png"
}
```

Real response:
```json
{
  "id": "f972511a-d732-4b48-9ed7-23daa58181c6",
  "code": "A",
  "label": "Grade A",
  "description": "Grade A reference (demo)",
  "sort_order": 0,
  "is_active": true,
  "reference_photos": [
    {
      "id": "63a3a92c-213e-49aa-a8e2-35f733de03cd",
      "object_key": "reference/A/155412fe85a0c2ada29621a09e9b7a9bdedf09ce0ecd7ac3e44da103f3564b6d.png",
      "caption": null,
      "content_type": "image/png",
      "part_id": null,
      "area_id": null
    }
  ]
}
```

### DELETE /api/v1/surface-grades/{grade_id}/reference-photos/{photo_id}
- Called: `DELETE /api/v1/surface-grades/f972511a-d732-4b48-9ed7-23daa58181c6/reference-photos/63a3a92c-213e-49aa-a8e2-35f733de03cd` · Role: Quality Manager · Status: **200** · 17.3 ms

Request:
```json
(no body)
```

Real response:
```json
{
  "message": "Reference photo deactivated"
}
```

## Inspections

### POST /api/v1/inspections
- Called: `POST /api/v1/inspections` · Role: Inspector · Status: **201** · 718.4 ms

Request:
```json
{
  "machine_id": "186cedb8-8b43-43a7-8ae7-ae218a171eed",
  "part_revision_id": "b918159d-5724-451a-8ec9-3f6c927f2879",
  "batch_lot": "LOT-CAP-24ddcc"
}
```

Real response:
```json
{
  "id": "a0960852-2501-498e-af67-5aede91bdf1d",
  "inspection_number": null,
  "status": "DRAFT",
  "version": 1,
  "revision_number": 1,
  "machine_id": "186cedb8-8b43-43a7-8ae7-ae218a171eed",
  "area_id": "f50102f1-6045-49d7-b44e-cb8cbb6b59f7",
  "part_revision_id": "b918159d-5724-451a-8ec9-3f6c927f2879",
  "template_version_id": "1ff99e5f-caa0-4c89-b30e-f9e2ea33b759",
  "inspector_id": "af7363d4-0176-4041-af9b-5069c8aad821",
  "surface_grade_id": null,
  "grade_note": null,
  "batch_lot": "LOT-CAP-24ddcc",
  "status_reasons": [],
  "submitted_at": null,
  "created_at": "2026-12-26T16:51:02.966800Z",
  "updated_at": "2026-12-26T16:51:02.966808Z",
  "machine": {
    "id": "186cedb8-8b43-43a7-8ae7-ae218a171eed",
    "code": "MLD-01",
    "name": "MLD Machine 01 [PLANT TO CONFIRM NAME]"
  },
  "part": {
    "id": "331aefa4-b549-480a-a6fa-f90cc76244e8",
    "part_number": "PN-CAP-24DDCC",
    "name": "Demo Capture Bracket",
    "revision_code": "B",
    "part_revision_id": "b918159d-5724-451a-8ec9-3f6c927f2879"
  },
  "inspector": {
    "id": "af7363d4-0176-4041-af9b-5069c8aad821",
    "full_name": "Demo Inspector",
    "username": "inspector01"
  },
  "machine_name": "MLD Machine 01 [PLANT TO CONFIRM NAME]",
  "inspector_name": "Demo Inspector",
  "area_name": "Moulding",
  "checkpoints": [
    {
      "id": "63b54f4d-0331-4d53-8d5b-09ac78ccda17",
      "checkpoint_id": "8e666a24-c7d4-42d6-a03a-6f23033774a3",
      "code": "CP-01",
      "label": "Checkpoint CP-01 [QE TO CONFIGURE]",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 1,
      "photo_required": false,
      "result_value": null,
      "numeric_value": null,
      "verdict": "UNSET",
      "remark": null,
      "snapshot": {
        "label": "Checkpoint CP-01 [QE TO CONFIGURE]",
        "instruction": null,
        "acceptance_criteria": null,
        "result_type": "PASS_FAIL",
        "is_required": true,
        "is_enabled": false,
        "sort_order": 1,
        "numeric_min": null,
        "numeric_max": null,
        "unit": null,
        "select_options": null,
        "ng_values": [
          "NG"
        ],
        "photo_required": false,
        "config": {}
      }
    },
    {
      "id": "708ff356-19e4-4bd3-938e-ddb0e06fd748",
      "checkpoint_id": "86485447-1dbf-4129-a907-737769985883",
      "code": "CP-02",
      "label": "Checkpoint CP-02 [QE TO CONFIGURE]",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 2,
      "photo_required": false,
      "result_value": null,
      "numeric_value": null,
      "verdict": "UNSET",
      "remark": null,
      "snapshot": {
        "label": "Checkpoint CP-02 [QE TO CONFIGURE]",
        "instruction": null,
        "acceptance_criteria": null,
        "result_type": "PASS_FAIL",
        "is_required": true,
        "is_enabled": false,
        "sort_order": 2,
        "numeric_min": null,
        "numeric_max": null,
        "unit": null,
        "select_options": null,
        "ng_values": [
          "NG"
        ],
        "photo_required": false,
        "config": {}
      }
    },
    {
      "id": "718ee8d2-76d3-46c0-a774-221d5e1432c5",
      "checkpoint_id": "784fec2a-1e4c-4806-bc1d-8ea7074f0e69",
      "code": "CP-03",
      "label": "Checkpoint CP-03 [QE TO CONFIGURE]",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 3,
      "photo_required": false,
      "result_value": null,
      "numeric_value": null,
      "verdict": "UNSET",
      "remark": null,
      "snapshot": {
        "label": "Checkpoint CP-03 [QE TO CONFIGURE]",
        "instruction": null,
        "acceptance_criteria": null,
        "result_type": "PASS_FAIL",
        "is_required": true,
        "is_enabled": false,
        "sort_order": 3,
        "numeric_min": null,
        "numeric_max": null,
        "unit": null,
        "select_options": null,
        "ng_values": [
          "NG"
        ],
        "photo_required": false,
        "config": {}
      }
    },
    {
      "id": "4d5f1e0d-1c44-4db9-a542-5ef16ff4fe97",
      "checkpoint_id": "fe018e50-a261-43ef-a3a9-8c6066ac8322",
      "code": "CP-04",
      "label": "Checkpoint CP-04 [QE TO CONFIGURE]",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 4,
      "photo_required": false,
      "result_value": null,
      "numeric_value": null,
      "verdict": "UNSET",
      "remark": null,
      "snapshot": {
        "label": "Checkpoint CP-04 [QE TO CONFIGURE]",
        "instruction": null,
        "acceptance_criteria": null,
        "result_type": "PASS_FAIL",
        "is_required": true,
        "is_enabled": false,
        "sort_order": 4,
        "numeric_min": null,
        "numeric_max": null,
        "unit": null,
        "select_options": null,
        "ng_values": [
          "NG"
        ],
        "photo_required": false,
        "config": {}
      }
    },
    {
      "id": "873738e1-3fcc-4daa-9921-d48e35cd2957",
      "checkpoint_id": "ed318f18-51c3-4d4d-9686-ddf8a055a862",
      "code": "CP-05",
      "label": "Checkpoint CP-05 [QE TO CONFIGURE]",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 5,
      "photo_required": false,
      "result_value": null,
      "numeric_value": null,
      "verdict": "UNSET",
      "remark": null,
      "snapshot": {
        "label": "Checkpoint CP-05 [QE TO CONFIGURE]",
        "instruction": null,
        "acceptance_criteria": null,
        "result_type": "PASS_FAIL",
        "is_required": true,
        "is_enabled": false,
        "sort_order": 5,
        "numeric_min": null,
        "numeric_max": null,
        "unit": null,
        "select_options": null,
        "ng_values": [
          "NG"
        ],
        "photo_required": false,
        "config": {}
      }
    },
    "... truncated: 15 more items (total 20)"
  ],
  "barcodes": [],
  "photos": [],
  "reviews": []
}
```

### GET /api/v1/inspections
- Called: `GET /api/v1/inspections?limit=5` · Role: Inspector · Status: **200** · 190.6 ms

Request:
```json
(no body)
```

Real response:
```json
{
  "data": [
    {
      "id": "a0960852-2501-498e-af67-5aede91bdf1d",
      "inspection_number": null,
      "status": "DRAFT",
      "version": 1,
      "revision_number": 1,
      "machine_id": "186cedb8-8b43-43a7-8ae7-ae218a171eed",
      "area_id": "f50102f1-6045-49d7-b44e-cb8cbb6b59f7",
      "part_revision_id": "b918159d-5724-451a-8ec9-3f6c927f2879",
      "template_version_id": "1ff99e5f-caa0-4c89-b30e-f9e2ea33b759",
      "inspector_id": "af7363d4-0176-4041-af9b-5069c8aad821",
      "surface_grade_id": null,
      "grade_note": null,
      "batch_lot": "LOT-CAP-24ddcc",
      "status_reasons": [],
      "submitted_at": null,
      "created_at": "2026-12-26T16:51:02.966800Z",
      "updated_at": "2026-12-26T16:51:02.966808Z",
      "machine": {
        "id": "186cedb8-8b43-43a7-8ae7-ae218a171eed",
        "code": "MLD-01",
        "name": "MLD Machine 01 [PLANT TO CONFIRM NAME]"
      },
      "part": {
        "id": "331aefa4-b549-480a-a6fa-f90cc76244e8",
        "part_number": "PN-CAP-24DDCC",
        "name": "Demo Capture Bracket",
        "revision_code": "B",
        "part_revision_id": "b918159d-5724-451a-8ec9-3f6c927f2879"
      },
      "inspector": {
        "id": "af7363d4-0176-4041-af9b-5069c8aad821",
        "full_name": "Demo Inspector",
        "username": "inspector01"
      },
      "machine_name": "MLD Machine 01 [PLANT TO CONFIRM NAME]",
      "inspector_name": "Demo Inspector",
      "area_name": "Moulding",
      "checkpoints": [],
      "barcodes": [],
      "photos": [],
      "reviews": []
    }
  ],
  "next_cursor": null,
  "has_more": false
}
```

### GET /api/v1/inspections/{inspection_id}
- Called: `GET /api/v1/inspections/a0960852-2501-498e-af67-5aede91bdf1d` · Role: Inspector · Status: **200** · 183.8 ms

Request:
```json
(no body)
```

Real response:
```json
{
  "id": "a0960852-2501-498e-af67-5aede91bdf1d",
  "inspection_number": null,
  "status": "DRAFT",
  "version": 1,
  "revision_number": 1,
  "machine_id": "186cedb8-8b43-43a7-8ae7-ae218a171eed",
  "area_id": "f50102f1-6045-49d7-b44e-cb8cbb6b59f7",
  "part_revision_id": "b918159d-5724-451a-8ec9-3f6c927f2879",
  "template_version_id": "1ff99e5f-caa0-4c89-b30e-f9e2ea33b759",
  "inspector_id": "af7363d4-0176-4041-af9b-5069c8aad821",
  "surface_grade_id": null,
  "grade_note": null,
  "batch_lot": "LOT-CAP-24ddcc",
  "status_reasons": [],
  "submitted_at": null,
  "created_at": "2026-12-26T16:51:02.966800Z",
  "updated_at": "2026-12-26T16:51:02.966808Z",
  "machine": {
    "id": "186cedb8-8b43-43a7-8ae7-ae218a171eed",
    "code": "MLD-01",
    "name": "MLD Machine 01 [PLANT TO CONFIRM NAME]"
  },
  "part": {
    "id": "331aefa4-b549-480a-a6fa-f90cc76244e8",
    "part_number": "PN-CAP-24DDCC",
    "name": "Demo Capture Bracket",
    "revision_code": "B",
    "part_revision_id": "b918159d-5724-451a-8ec9-3f6c927f2879"
  },
  "inspector": {
    "id": "af7363d4-0176-4041-af9b-5069c8aad821",
    "full_name": "Demo Inspector",
    "username": "inspector01"
  },
  "machine_name": "MLD Machine 01 [PLANT TO CONFIRM NAME]",
  "inspector_name": "Demo Inspector",
  "area_name": "Moulding",
  "checkpoints": [
    {
      "id": "63b54f4d-0331-4d53-8d5b-09ac78ccda17",
      "checkpoint_id": "8e666a24-c7d4-42d6-a03a-6f23033774a3",
      "code": "CP-01",
      "label": "Checkpoint CP-01 [QE TO CONFIGURE]",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 1,
      "photo_required": false,
      "result_value": null,
      "numeric_value": null,
      "verdict": "UNSET",
      "remark": null,
      "snapshot": {
        "label": "Checkpoint CP-01 [QE TO CONFIGURE]",
        "instruction": null,
        "acceptance_criteria": null,
        "result_type": "PASS_FAIL",
        "is_required": true,
        "is_enabled": false,
        "sort_order": 1,
        "numeric_min": null,
        "numeric_max": null,
        "unit": null,
        "select_options": null,
        "ng_values": [
          "NG"
        ],
        "photo_required": false,
        "config": {}
      }
    },
    {
      "id": "708ff356-19e4-4bd3-938e-ddb0e06fd748",
      "checkpoint_id": "86485447-1dbf-4129-a907-737769985883",
      "code": "CP-02",
      "label": "Checkpoint CP-02 [QE TO CONFIGURE]",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 2,
      "photo_required": false,
      "result_value": null,
      "numeric_value": null,
      "verdict": "UNSET",
      "remark": null,
      "snapshot": {
        "label": "Checkpoint CP-02 [QE TO CONFIGURE]",
        "instruction": null,
        "acceptance_criteria": null,
        "result_type": "PASS_FAIL",
        "is_required": true,
        "is_enabled": false,
        "sort_order": 2,
        "numeric_min": null,
        "numeric_max": null,
        "unit": null,
        "select_options": null,
        "ng_values": [
          "NG"
        ],
        "photo_required": false,
        "config": {}
      }
    },
    {
      "id": "718ee8d2-76d3-46c0-a774-221d5e1432c5",
      "checkpoint_id": "784fec2a-1e4c-4806-bc1d-8ea7074f0e69",
      "code": "CP-03",
      "label": "Checkpoint CP-03 [QE TO CONFIGURE]",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 3,
      "photo_required": false,
      "result_value": null,
      "numeric_value": null,
      "verdict": "UNSET",
      "remark": null,
      "snapshot": {
        "label": "Checkpoint CP-03 [QE TO CONFIGURE]",
        "instruction": null,
        "acceptance_criteria": null,
        "result_type": "PASS_FAIL",
        "is_required": true,
        "is_enabled": false,
        "sort_order": 3,
        "numeric_min": null,
        "numeric_max": null,
        "unit": null,
        "select_options": null,
        "ng_values": [
          "NG"
        ],
        "photo_required": false,
        "config": {}
      }
    },
    {
      "id": "4d5f1e0d-1c44-4db9-a542-5ef16ff4fe97",
      "checkpoint_id": "fe018e50-a261-43ef-a3a9-8c6066ac8322",
      "code": "CP-04",
      "label": "Checkpoint CP-04 [QE TO CONFIGURE]",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 4,
      "photo_required": false,
      "result_value": null,
      "numeric_value": null,
      "verdict": "UNSET",
      "remark": null,
      "snapshot": {
        "label": "Checkpoint CP-04 [QE TO CONFIGURE]",
        "instruction": null,
        "acceptance_criteria": null,
        "result_type": "PASS_FAIL",
        "is_required": true,
        "is_enabled": false,
        "sort_order": 4,
        "numeric_min": null,
        "numeric_max": null,
        "unit": null,
        "select_options": null,
        "ng_values": [
          "NG"
        ],
        "photo_required": false,
        "config": {}
      }
    },
    {
      "id": "873738e1-3fcc-4daa-9921-d48e35cd2957",
      "checkpoint_id": "ed318f18-51c3-4d4d-9686-ddf8a055a862",
      "code": "CP-05",
      "label": "Checkpoint CP-05 [QE TO CONFIGURE]",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 5,
      "photo_required": false,
      "result_value": null,
      "numeric_value": null,
      "verdict": "UNSET",
      "remark": null,
      "snapshot": {
        "label": "Checkpoint CP-05 [QE TO CONFIGURE]",
        "instruction": null,
        "acceptance_criteria": null,
        "result_type": "PASS_FAIL",
        "is_required": true,
        "is_enabled": false,
        "sort_order": 5,
        "numeric_min": null,
        "numeric_max": null,
        "unit": null,
        "select_options": null,
        "ng_values": [
          "NG"
        ],
        "photo_required": false,
        "config": {}
      }
    },
    "... truncated: 15 more items (total 20)"
  ],
  "barcodes": [],
  "photos": [],
  "reviews": []
}
```

### PATCH /api/v1/inspections/{inspection_id}
- Called: `PATCH /api/v1/inspections/a0960852-2501-498e-af67-5aede91bdf1d` · Role: Inspector · Status: **200** · 200.0 ms

Request:
```json
{
  "surface_grade_id": "f972511a-d732-4b48-9ed7-23daa58181c6",
  "grade_note": "Demo capture",
  "expected_version": 1
}
```

Real response:
```json
{
  "id": "a0960852-2501-498e-af67-5aede91bdf1d",
  "inspection_number": null,
  "status": "DRAFT",
  "version": 2,
  "revision_number": 1,
  "machine_id": "186cedb8-8b43-43a7-8ae7-ae218a171eed",
  "area_id": "f50102f1-6045-49d7-b44e-cb8cbb6b59f7",
  "part_revision_id": "b918159d-5724-451a-8ec9-3f6c927f2879",
  "template_version_id": "1ff99e5f-caa0-4c89-b30e-f9e2ea33b759",
  "inspector_id": "af7363d4-0176-4041-af9b-5069c8aad821",
  "surface_grade_id": "f972511a-d732-4b48-9ed7-23daa58181c6",
  "grade_note": "Demo capture",
  "batch_lot": "LOT-CAP-24ddcc",
  "status_reasons": [],
  "submitted_at": null,
  "created_at": "2026-12-26T16:51:02.966800Z",
  "updated_at": "2026-12-26T16:51:03.667622Z",
  "machine": {
    "id": "186cedb8-8b43-43a7-8ae7-ae218a171eed",
    "code": "MLD-01",
    "name": "MLD Machine 01 [PLANT TO CONFIRM NAME]"
  },
  "part": {
    "id": "331aefa4-b549-480a-a6fa-f90cc76244e8",
    "part_number": "PN-CAP-24DDCC",
    "name": "Demo Capture Bracket",
    "revision_code": "B",
    "part_revision_id": "b918159d-5724-451a-8ec9-3f6c927f2879"
  },
  "inspector": {
    "id": "af7363d4-0176-4041-af9b-5069c8aad821",
    "full_name": "Demo Inspector",
    "username": "inspector01"
  },
  "machine_name": "MLD Machine 01 [PLANT TO CONFIRM NAME]",
  "inspector_name": "Demo Inspector",
  "area_name": "Moulding",
  "checkpoints": [
    {
      "id": "63b54f4d-0331-4d53-8d5b-09ac78ccda17",
      "checkpoint_id": "8e666a24-c7d4-42d6-a03a-6f23033774a3",
      "code": "CP-01",
      "label": "Checkpoint CP-01 [QE TO CONFIGURE]",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 1,
      "photo_required": false,
      "result_value": null,
      "numeric_value": null,
      "verdict": "UNSET",
      "remark": null,
      "snapshot": {
        "label": "Checkpoint CP-01 [QE TO CONFIGURE]",
        "instruction": null,
        "acceptance_criteria": null,
        "result_type": "PASS_FAIL",
        "is_required": true,
        "is_enabled": false,
        "sort_order": 1,
        "numeric_min": null,
        "numeric_max": null,
        "unit": null,
        "select_options": null,
        "ng_values": [
          "NG"
        ],
        "photo_required": false,
        "config": {}
      }
    },
    {
      "id": "708ff356-19e4-4bd3-938e-ddb0e06fd748",
      "checkpoint_id": "86485447-1dbf-4129-a907-737769985883",
      "code": "CP-02",
      "label": "Checkpoint CP-02 [QE TO CONFIGURE]",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 2,
      "photo_required": false,
      "result_value": null,
      "numeric_value": null,
      "verdict": "UNSET",
      "remark": null,
      "snapshot": {
        "label": "Checkpoint CP-02 [QE TO CONFIGURE]",
        "instruction": null,
        "acceptance_criteria": null,
        "result_type": "PASS_FAIL",
        "is_required": true,
        "is_enabled": false,
        "sort_order": 2,
        "numeric_min": null,
        "numeric_max": null,
        "unit": null,
        "select_options": null,
        "ng_values": [
          "NG"
        ],
        "photo_required": false,
        "config": {}
      }
    },
    {
      "id": "718ee8d2-76d3-46c0-a774-221d5e1432c5",
      "checkpoint_id": "784fec2a-1e4c-4806-bc1d-8ea7074f0e69",
      "code": "CP-03",
      "label": "Checkpoint CP-03 [QE TO CONFIGURE]",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 3,
      "photo_required": false,
      "result_value": null,
      "numeric_value": null,
      "verdict": "UNSET",
      "remark": null,
      "snapshot": {
        "label": "Checkpoint CP-03 [QE TO CONFIGURE]",
        "instruction": null,
        "acceptance_criteria": null,
        "result_type": "PASS_FAIL",
        "is_required": true,
        "is_enabled": false,
        "sort_order": 3,
        "numeric_min": null,
        "numeric_max": null,
        "unit": null,
        "select_options": null,
        "ng_values": [
          "NG"
        ],
        "photo_required": false,
        "config": {}
      }
    },
    {
      "id": "4d5f1e0d-1c44-4db9-a542-5ef16ff4fe97",
      "checkpoint_id": "fe018e50-a261-43ef-a3a9-8c6066ac8322",
      "code": "CP-04",
      "label": "Checkpoint CP-04 [QE TO CONFIGURE]",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 4,
      "photo_required": false,
      "result_value": null,
      "numeric_value": null,
      "verdict": "UNSET",
      "remark": null,
      "snapshot": {
        "label": "Checkpoint CP-04 [QE TO CONFIGURE]",
        "instruction": null,
        "acceptance_criteria": null,
        "result_type": "PASS_FAIL",
        "is_required": true,
        "is_enabled": false,
        "sort_order": 4,
        "numeric_min": null,
        "numeric_max": null,
        "unit": null,
        "select_options": null,
        "ng_values": [
          "NG"
        ],
        "photo_required": false,
        "config": {}
      }
    },
    {
      "id": "873738e1-3fcc-4daa-9921-d48e35cd2957",
      "checkpoint_id": "ed318f18-51c3-4d4d-9686-ddf8a055a862",
      "code": "CP-05",
      "label": "Checkpoint CP-05 [QE TO CONFIGURE]",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 5,
      "photo_required": false,
      "result_value": null,
      "numeric_value": null,
      "verdict": "UNSET",
      "remark": null,
      "snapshot": {
        "label": "Checkpoint CP-05 [QE TO CONFIGURE]",
        "instruction": null,
        "acceptance_criteria": null,
        "result_type": "PASS_FAIL",
        "is_required": true,
        "is_enabled": false,
        "sort_order": 5,
        "numeric_min": null,
        "numeric_max": null,
        "unit": null,
        "select_options": null,
        "ng_values": [
          "NG"
        ],
        "photo_required": false,
        "config": {}
      }
    },
    "... truncated: 15 more items (total 20)"
  ],
  "barcodes": [],
  "photos": [],
  "reviews": []
}
```

### PUT /api/v1/inspections/{inspection_id}/checkpoints
- Called: `PUT /api/v1/inspections/a0960852-2501-498e-af67-5aede91bdf1d/checkpoints` · Role: Inspector · Status: **200** · 295.1 ms

Request:
```json
{
  "results": [
    {
      "checkpoint_id": "8e666a24-c7d4-42d6-a03a-6f23033774a3",
      "result_value": "OK"
    },
    {
      "checkpoint_id": "86485447-1dbf-4129-a907-737769985883",
      "result_value": "OK"
    },
    {
      "checkpoint_id": "784fec2a-1e4c-4806-bc1d-8ea7074f0e69",
      "result_value": "OK"
    }
  ],
  "expected_version": 2
}
```

Real response:
```json
{
  "id": "a0960852-2501-498e-af67-5aede91bdf1d",
  "inspection_number": null,
  "status": "DRAFT",
  "version": 3,
  "revision_number": 1,
  "machine_id": "186cedb8-8b43-43a7-8ae7-ae218a171eed",
  "area_id": "f50102f1-6045-49d7-b44e-cb8cbb6b59f7",
  "part_revision_id": "b918159d-5724-451a-8ec9-3f6c927f2879",
  "template_version_id": "1ff99e5f-caa0-4c89-b30e-f9e2ea33b759",
  "inspector_id": "af7363d4-0176-4041-af9b-5069c8aad821",
  "surface_grade_id": "f972511a-d732-4b48-9ed7-23daa58181c6",
  "grade_note": "Demo capture",
  "batch_lot": "LOT-CAP-24ddcc",
  "status_reasons": [],
  "submitted_at": null,
  "created_at": "2026-12-26T16:51:02.966800Z",
  "updated_at": "2026-12-26T16:51:03.859408Z",
  "machine": {
    "id": "186cedb8-8b43-43a7-8ae7-ae218a171eed",
    "code": "MLD-01",
    "name": "MLD Machine 01 [PLANT TO CONFIRM NAME]"
  },
  "part": {
    "id": "331aefa4-b549-480a-a6fa-f90cc76244e8",
    "part_number": "PN-CAP-24DDCC",
    "name": "Demo Capture Bracket",
    "revision_code": "B",
    "part_revision_id": "b918159d-5724-451a-8ec9-3f6c927f2879"
  },
  "inspector": {
    "id": "af7363d4-0176-4041-af9b-5069c8aad821",
    "full_name": "Demo Inspector",
    "username": "inspector01"
  },
  "machine_name": "MLD Machine 01 [PLANT TO CONFIRM NAME]",
  "inspector_name": "Demo Inspector",
  "area_name": "Moulding",
  "checkpoints": [
    {
      "id": "63b54f4d-0331-4d53-8d5b-09ac78ccda17",
      "checkpoint_id": "8e666a24-c7d4-42d6-a03a-6f23033774a3",
      "code": "CP-01",
      "label": "Checkpoint CP-01 [QE TO CONFIGURE]",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 1,
      "photo_required": false,
      "result_value": "OK",
      "numeric_value": null,
      "verdict": "UNSET",
      "remark": null,
      "snapshot": {
        "label": "Checkpoint CP-01 [QE TO CONFIGURE]",
        "instruction": null,
        "acceptance_criteria": null,
        "result_type": "PASS_FAIL",
        "is_required": true,
        "is_enabled": false,
        "sort_order": 1,
        "numeric_min": null,
        "numeric_max": null,
        "unit": null,
        "select_options": null,
        "ng_values": [
          "NG"
        ],
        "photo_required": false,
        "config": {}
      }
    },
    {
      "id": "708ff356-19e4-4bd3-938e-ddb0e06fd748",
      "checkpoint_id": "86485447-1dbf-4129-a907-737769985883",
      "code": "CP-02",
      "label": "Checkpoint CP-02 [QE TO CONFIGURE]",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 2,
      "photo_required": false,
      "result_value": "OK",
      "numeric_value": null,
      "verdict": "UNSET",
      "remark": null,
      "snapshot": {
        "label": "Checkpoint CP-02 [QE TO CONFIGURE]",
        "instruction": null,
        "acceptance_criteria": null,
        "result_type": "PASS_FAIL",
        "is_required": true,
        "is_enabled": false,
        "sort_order": 2,
        "numeric_min": null,
        "numeric_max": null,
        "unit": null,
        "select_options": null,
        "ng_values": [
          "NG"
        ],
        "photo_required": false,
        "config": {}
      }
    },
    {
      "id": "718ee8d2-76d3-46c0-a774-221d5e1432c5",
      "checkpoint_id": "784fec2a-1e4c-4806-bc1d-8ea7074f0e69",
      "code": "CP-03",
      "label": "Checkpoint CP-03 [QE TO CONFIGURE]",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 3,
      "photo_required": false,
      "result_value": "OK",
      "numeric_value": null,
      "verdict": "UNSET",
      "remark": null,
      "snapshot": {
        "label": "Checkpoint CP-03 [QE TO CONFIGURE]",
        "instruction": null,
        "acceptance_criteria": null,
        "result_type": "PASS_FAIL",
        "is_required": true,
        "is_enabled": false,
        "sort_order": 3,
        "numeric_min": null,
        "numeric_max": null,
        "unit": null,
        "select_options": null,
        "ng_values": [
          "NG"
        ],
        "photo_required": false,
        "config": {}
      }
    },
    {
      "id": "4d5f1e0d-1c44-4db9-a542-5ef16ff4fe97",
      "checkpoint_id": "fe018e50-a261-43ef-a3a9-8c6066ac8322",
      "code": "CP-04",
      "label": "Checkpoint CP-04 [QE TO CONFIGURE]",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 4,
      "photo_required": false,
      "result_value": null,
      "numeric_value": null,
      "verdict": "UNSET",
      "remark": null,
      "snapshot": {
        "label": "Checkpoint CP-04 [QE TO CONFIGURE]",
        "instruction": null,
        "acceptance_criteria": null,
        "result_type": "PASS_FAIL",
        "is_required": true,
        "is_enabled": false,
        "sort_order": 4,
        "numeric_min": null,
        "numeric_max": null,
        "unit": null,
        "select_options": null,
        "ng_values": [
          "NG"
        ],
        "photo_required": false,
        "config": {}
      }
    },
    {
      "id": "873738e1-3fcc-4daa-9921-d48e35cd2957",
      "checkpoint_id": "ed318f18-51c3-4d4d-9686-ddf8a055a862",
      "code": "CP-05",
      "label": "Checkpoint CP-05 [QE TO CONFIGURE]",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 5,
      "photo_required": false,
      "result_value": null,
      "numeric_value": null,
      "verdict": "UNSET",
      "remark": null,
      "snapshot": {
        "label": "Checkpoint CP-05 [QE TO CONFIGURE]",
        "instruction": null,
        "acceptance_criteria": null,
        "result_type": "PASS_FAIL",
        "is_required": true,
        "is_enabled": false,
        "sort_order": 5,
        "numeric_min": null,
        "numeric_max": null,
        "unit": null,
        "select_options": null,
        "ng_values": [
          "NG"
        ],
        "photo_required": false,
        "config": {}
      }
    },
    "... truncated: 15 more items (total 20)"
  ],
  "barcodes": [],
  "photos": [],
  "reviews": []
}
```

### PUT /api/v1/inspections/{inspection_id}/barcodes
- Called: `PUT /api/v1/inspections/a0960852-2501-498e-af67-5aede91bdf1d/barcodes` · Role: Inspector · Status: **200** · 222.5 ms

Request:
```json
{
  "barcodes": [
    {
      "barcode_type": "INTERNAL",
      "value": "INT-CAP-24ddcc"
    },
    {
      "barcode_type": "EXTERNAL",
      "value": "EXT-CAP-24ddcc"
    },
    {
      "barcode_type": "BIN_CARD",
      "value": "BIN-CAP-24ddcc"
    }
  ],
  "expected_version": 3
}
```

Real response:
```json
{
  "id": "a0960852-2501-498e-af67-5aede91bdf1d",
  "inspection_number": null,
  "status": "DRAFT",
  "version": 4,
  "revision_number": 1,
  "machine_id": "186cedb8-8b43-43a7-8ae7-ae218a171eed",
  "area_id": "f50102f1-6045-49d7-b44e-cb8cbb6b59f7",
  "part_revision_id": "b918159d-5724-451a-8ec9-3f6c927f2879",
  "template_version_id": "1ff99e5f-caa0-4c89-b30e-f9e2ea33b759",
  "inspector_id": "af7363d4-0176-4041-af9b-5069c8aad821",
  "surface_grade_id": "f972511a-d732-4b48-9ed7-23daa58181c6",
  "grade_note": "Demo capture",
  "batch_lot": "LOT-CAP-24ddcc",
  "status_reasons": [],
  "submitted_at": null,
  "created_at": "2026-12-26T16:51:02.966800Z",
  "updated_at": "2026-12-26T16:51:04.174829Z",
  "machine": {
    "id": "186cedb8-8b43-43a7-8ae7-ae218a171eed",
    "code": "MLD-01",
    "name": "MLD Machine 01 [PLANT TO CONFIRM NAME]"
  },
  "part": {
    "id": "331aefa4-b549-480a-a6fa-f90cc76244e8",
    "part_number": "PN-CAP-24DDCC",
    "name": "Demo Capture Bracket",
    "revision_code": "B",
    "part_revision_id": "b918159d-5724-451a-8ec9-3f6c927f2879"
  },
  "inspector": {
    "id": "af7363d4-0176-4041-af9b-5069c8aad821",
    "full_name": "Demo Inspector",
    "username": "inspector01"
  },
  "machine_name": "MLD Machine 01 [PLANT TO CONFIRM NAME]",
  "inspector_name": "Demo Inspector",
  "area_name": "Moulding",
  "checkpoints": [
    {
      "id": "63b54f4d-0331-4d53-8d5b-09ac78ccda17",
      "checkpoint_id": "8e666a24-c7d4-42d6-a03a-6f23033774a3",
      "code": "CP-01",
      "label": "Checkpoint CP-01 [QE TO CONFIGURE]",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 1,
      "photo_required": false,
      "result_value": "OK",
      "numeric_value": null,
      "verdict": "UNSET",
      "remark": null,
      "snapshot": {
        "label": "Checkpoint CP-01 [QE TO CONFIGURE]",
        "instruction": null,
        "acceptance_criteria": null,
        "result_type": "PASS_FAIL",
        "is_required": true,
        "is_enabled": false,
        "sort_order": 1,
        "numeric_min": null,
        "numeric_max": null,
        "unit": null,
        "select_options": null,
        "ng_values": [
          "NG"
        ],
        "photo_required": false,
        "config": {}
      }
    },
    {
      "id": "708ff356-19e4-4bd3-938e-ddb0e06fd748",
      "checkpoint_id": "86485447-1dbf-4129-a907-737769985883",
      "code": "CP-02",
      "label": "Checkpoint CP-02 [QE TO CONFIGURE]",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 2,
      "photo_required": false,
      "result_value": "OK",
      "numeric_value": null,
      "verdict": "UNSET",
      "remark": null,
      "snapshot": {
        "label": "Checkpoint CP-02 [QE TO CONFIGURE]",
        "instruction": null,
        "acceptance_criteria": null,
        "result_type": "PASS_FAIL",
        "is_required": true,
        "is_enabled": false,
        "sort_order": 2,
        "numeric_min": null,
        "numeric_max": null,
        "unit": null,
        "select_options": null,
        "ng_values": [
          "NG"
        ],
        "photo_required": false,
        "config": {}
      }
    },
    {
      "id": "718ee8d2-76d3-46c0-a774-221d5e1432c5",
      "checkpoint_id": "784fec2a-1e4c-4806-bc1d-8ea7074f0e69",
      "code": "CP-03",
      "label": "Checkpoint CP-03 [QE TO CONFIGURE]",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 3,
      "photo_required": false,
      "result_value": "OK",
      "numeric_value": null,
      "verdict": "UNSET",
      "remark": null,
      "snapshot": {
        "label": "Checkpoint CP-03 [QE TO CONFIGURE]",
        "instruction": null,
        "acceptance_criteria": null,
        "result_type": "PASS_FAIL",
        "is_required": true,
        "is_enabled": false,
        "sort_order": 3,
        "numeric_min": null,
        "numeric_max": null,
        "unit": null,
        "select_options": null,
        "ng_values": [
          "NG"
        ],
        "photo_required": false,
        "config": {}
      }
    },
    {
      "id": "4d5f1e0d-1c44-4db9-a542-5ef16ff4fe97",
      "checkpoint_id": "fe018e50-a261-43ef-a3a9-8c6066ac8322",
      "code": "CP-04",
      "label": "Checkpoint CP-04 [QE TO CONFIGURE]",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 4,
      "photo_required": false,
      "result_value": null,
      "numeric_value": null,
      "verdict": "UNSET",
      "remark": null,
      "snapshot": {
        "label": "Checkpoint CP-04 [QE TO CONFIGURE]",
        "instruction": null,
        "acceptance_criteria": null,
        "result_type": "PASS_FAIL",
        "is_required": true,
        "is_enabled": false,
        "sort_order": 4,
        "numeric_min": null,
        "numeric_max": null,
        "unit": null,
        "select_options": null,
        "ng_values": [
          "NG"
        ],
        "photo_required": false,
        "config": {}
      }
    },
    {
      "id": "873738e1-3fcc-4daa-9921-d48e35cd2957",
      "checkpoint_id": "ed318f18-51c3-4d4d-9686-ddf8a055a862",
      "code": "CP-05",
      "label": "Checkpoint CP-05 [QE TO CONFIGURE]",
      "result_type": "PASS_FAIL",
      "is_required": true,
      "is_enabled": false,
      "sort_order": 5,
      "photo_required": false,
      "result_value": null,
      "numeric_value": null,
      "verdict": "UNSET",
      "remark": null,
      "snapshot": {
        "label": "Checkpoint CP-05 [QE TO CONFIGURE]",
        "instruction": null,
        "acceptance_criteria": null,
        "result_type": "PASS_FAIL",
        "is_required": true,
        "is_enabled": false,
        "sort_order": 5,
        "numeric_min": null,
        "numeric_max": null,
        "unit": null,
        "select_options": null,
        "ng_values": [
          "NG"
        ],
        "photo_required": false,
        "config": {}
      }
    },
    "... truncated: 15 more items (total 20)"
  ],
  "barcodes": [
    {
      "id": "64b595e5-511b-4f58-a625-1e4e015403ad",
      "barcode_type": "INTERNAL",
      "value": "INT-CAP-24ddcc",
      "normalized_value": "INT-CAP-24DDCC",
      "scan_source": "SCAN",
      "manual_reason": null,
      "validation_status": "VALID",
      "scanned_at": "2026-12-26T16:51:04.168584Z"
    },
    {
      "id": "27fad2df-7d43-41b3-99f4-ac7048b6d9cb",
      "barcode_type": "EXTERNAL",
      "value": "EXT-CAP-24ddcc",
      "normalized_value": "EXT-CAP-24DDCC",
      "scan_source": "SCAN",
      "manual_reason": null,
      "validation_status": "VALID",
      "scanned_at": "2026-12-26T16:51:04.170008Z"
    },
    {
      "id": "e09e4bbf-1822-429c-bdfd-8f310c2699b6",
      "barcode_type": "BIN_CARD",
      "value": "BIN-CAP-24ddcc",
      "normalized_value": "BIN-CAP-24DDCC",
      "scan_source": "SCAN",
      "manual_reason": null,
      "validation_status": "VALID",
      "scanned_at": "2026-12-26T16:51:04.170572Z"
    }
  ],
  "photos": [],
  "reviews": []
}
```

### POST /api/v1/inspections/{inspection_id}/submit
- Called: `POST /api/v1/inspections/a0960852-2501-498e-af67-5aede91bdf1d/submit` · Role: Inspector · Status: **200** · 198.2 ms

Request:
```json
{
  "expected_version": 4
}
```

Real response:
```json
{
  "id": "a0960852-2501-498e-af67-5aede91bdf1d",
  "inspection_number": "FPA-2026-000001",
  "status": "UNDER_REVIEW",
  "status_reasons": [
    {
      "code": "GRADE_OUTCOME",
      "grade": "A",
      "message": "Surface grade A policy outcome: REVIEW"
    },
    {
      "code": "RULES_NOT_CONFIGURED",
      "message": "Quality rules not fully configured; routed to Quality Engineer"
    }
  ],
  "submitted_at": "2026-12-26T16:51:05.336294Z",
  "version": 5
}
```

### GET /api/v1/inspections/{inspection_id}/revisions
- Called: `GET /api/v1/inspections/a0960852-2501-498e-af67-5aede91bdf1d/revisions` · Role: Quality Engineer · Status: **200** · 29.0 ms

Request:
```json
(no body)
```

Real response:
```json
[]
```

### POST /api/v1/inspections/barcode-lookup
- Called: `POST /api/v1/inspections/barcode-lookup?value=INT-CAP-24ddcc` · Role: Quality Engineer · Status: **200** · 308.7 ms

Request:
```json
{}
```

Real response:
```json
{
  "data": [
    {
      "id": "a0960852-2501-498e-af67-5aede91bdf1d",
      "inspection_number": "FPA-2026-000001",
      "status": "UNDER_REVIEW",
      "version": 5,
      "revision_number": 1,
      "machine_id": "186cedb8-8b43-43a7-8ae7-ae218a171eed",
      "area_id": "f50102f1-6045-49d7-b44e-cb8cbb6b59f7",
      "part_revision_id": "b918159d-5724-451a-8ec9-3f6c927f2879",
      "template_version_id": "1ff99e5f-caa0-4c89-b30e-f9e2ea33b759",
      "inspector_id": "af7363d4-0176-4041-af9b-5069c8aad821",
      "surface_grade_id": "f972511a-d732-4b48-9ed7-23daa58181c6",
      "grade_note": "Demo capture",
      "batch_lot": "LOT-CAP-24ddcc",
      "status_reasons": [
        {
          "code": "GRADE_OUTCOME",
          "grade": "A",
          "message": "Surface grade A policy outcome: REVIEW"
        },
        {
          "code": "RULES_NOT_CONFIGURED",
          "message": "Quality rules not fully configured; routed to Quality Engineer"
        }
      ],
      "submitted_at": "2026-12-26T16:51:05.336294Z",
      "created_at": "2026-12-26T16:51:02.966800Z",
      "updated_at": "2026-12-26T16:51:05.354604Z",
      "machine": {
        "id": "186cedb8-8b43-43a7-8ae7-ae218a171eed",
        "code": "MLD-01",
        "name": "MLD Machine 01 [PLANT TO CONFIRM NAME]"
      },
      "part": {
        "id": "331aefa4-b549-480a-a6fa-f90cc76244e8",
        "part_number": "PN-CAP-24DDCC",
        "name": "Demo Capture Bracket",
        "revision_code": "B",
        "part_revision_id": "b918159d-5724-451a-8ec9-3f6c927f2879"
      },
      "inspector": {
        "id": "af7363d4-0176-4041-af9b-5069c8aad821",
        "full_name": "Demo Inspector",
        "username": "inspector01"
      },
      "machine_name": "MLD Machine 01 [PLANT TO CONFIRM NAME]",
      "inspector_name": "Demo Inspector",
      "area_name": "Moulding",
      "checkpoints": [],
      "barcodes": [],
      "photos": [],
      "reviews": []
    }
  ],
  "next_cursor": null,
  "has_more": false
}
```

### DELETE /api/v1/inspections/{inspection_id}
- Called: `DELETE /api/v1/inspections/194b4aa4-ef4b-4c16-b686-a415329e2850` · Role: Inspector · Status: **200** · 1701.7 ms

Request:
```json
(no body)
```

Real response:
```json
{
  "message": "Draft deleted"
}
```

## Photos

### POST /api/v1/inspections/{inspection_id}/photos
- Called: `POST /api/v1/inspections/a0960852-2501-498e-af67-5aede91bdf1d/photos` · Role: Inspector · Status: **201** · 126.3 ms

Request:
```json
{
  "photo_type": "CHECKPOINT",
  "content_type": "image/png",
  "caption": "Demo capture photo"
}
```

Real response:
```json
{
  "id": "da85da5a-7f5e-44e8-8a92-b1e2e16d2dbc",
  "inspection_id": "a0960852-2501-498e-af67-5aede91bdf1d",
  "checkpoint_id": null,
  "photo_type": "CHECKPOINT",
  "content_type": "image/png",
  "size_bytes": 0,
  "sha256": null,
  "upload_status": "PENDING_UPLOAD",
  "caption": "Demo capture photo",
  "upload_url": "/api/v1/photos/da85da5a-7f5e-44e8-8a92-b1e2e16d2dbc/upload",
  "created_at": "2026-12-26T16:51:04.378140Z"
}
```

### POST /api/v1/photos/{photo_id}/upload
- Called: `POST /api/v1/photos/da85da5a-7f5e-44e8-8a92-b1e2e16d2dbc/upload` · Role: Inspector · Status: **200** · 356.7 ms

Request:
```json
{
  "_multipart_file": [
    "file"
  ],
  "filename": "demo-photo.png",
  "content_type": "image/png"
}
```

Real response:
```json
{
  "id": "da85da5a-7f5e-44e8-8a92-b1e2e16d2dbc",
  "inspection_id": "a0960852-2501-498e-af67-5aede91bdf1d",
  "checkpoint_id": null,
  "photo_type": "CHECKPOINT",
  "content_type": "image/png",
  "size_bytes": 68,
  "sha256": "155412fe85a0c2ada29621a09e9b7a9bdedf09ce0ecd7ac3e44da103f3564b6d",
  "upload_status": "READY",
  "caption": "Demo capture photo",
  "upload_url": null,
  "created_at": "2026-12-26T16:51:04.378140Z"
}
```

### POST /api/v1/photos/{photo_id}/finalize
- Called: `POST /api/v1/photos/da85da5a-7f5e-44e8-8a92-b1e2e16d2dbc/finalize` · Role: Inspector · Status: **200** · 177.2 ms

Request:
```json
{}
```

Real response:
```json
{
  "id": "da85da5a-7f5e-44e8-8a92-b1e2e16d2dbc",
  "inspection_id": "a0960852-2501-498e-af67-5aede91bdf1d",
  "checkpoint_id": null,
  "photo_type": "CHECKPOINT",
  "content_type": "image/png",
  "size_bytes": 68,
  "sha256": "155412fe85a0c2ada29621a09e9b7a9bdedf09ce0ecd7ac3e44da103f3564b6d",
  "upload_status": "READY",
  "caption": "Demo capture photo",
  "upload_url": null,
  "created_at": "2026-12-26T16:51:04.378140Z"
}
```

### GET /api/v1/photos/{photo_id}/download-url
- Called: `GET /api/v1/photos/da85da5a-7f5e-44e8-8a92-b1e2e16d2dbc/download-url` · Role: Inspector · Status: **200** · 116.4 ms

Request:
```json
(no body)
```

Real response:
```json
{
  "url": "/api/v1/photos/da85da5a-7f5e-44e8-8a92-b1e2e16d2dbc/content",
  "expires_in_seconds": 900
}
```

### GET /api/v1/photos/{photo_id}/content
- Called: `GET /api/v1/photos/da85da5a-7f5e-44e8-8a92-b1e2e16d2dbc/content` · Role: Inspector · Status: **200** · 107.3 ms

Request:
```json
(no body)
```

Real response:
```json
{
  "_binary_response": true,
  "content_type": "image/png",
  "size_bytes": 68,
  "sha256": "155412fe85a0c2ada29621a09e9b7a9bdedf09ce0ecd7ac3e44da103f3564b6d",
  "first_bytes_hex": "89504e470d0a1a0a0000000d49484452"
}
```

### DELETE /api/v1/photos/{photo_id}
- Called: `DELETE /api/v1/photos/da85da5a-7f5e-44e8-8a92-b1e2e16d2dbc` · Role: Inspector · Status: **200** · 88.0 ms

Request:
```json
(no body)
```

Real response:
```json
{
  "message": "Photo deleted"
}
```

## Reviews

### GET /api/v1/reviews/queue
- Called: `GET /api/v1/reviews/queue?limit=5` · Role: Quality Engineer · Status: **200** · 162.6 ms

Request:
```json
(no body)
```

Real response:
```json
{
  "data": [
    {
      "id": "a0960852-2501-498e-af67-5aede91bdf1d",
      "inspection_number": "FPA-2026-000001",
      "status": "UNDER_REVIEW",
      "version": 5,
      "revision_number": 1,
      "machine_id": "186cedb8-8b43-43a7-8ae7-ae218a171eed",
      "area_id": "f50102f1-6045-49d7-b44e-cb8cbb6b59f7",
      "part_revision_id": "b918159d-5724-451a-8ec9-3f6c927f2879",
      "template_version_id": "1ff99e5f-caa0-4c89-b30e-f9e2ea33b759",
      "inspector_id": "af7363d4-0176-4041-af9b-5069c8aad821",
      "surface_grade_id": "f972511a-d732-4b48-9ed7-23daa58181c6",
      "grade_note": "Demo capture",
      "batch_lot": "LOT-CAP-24ddcc",
      "status_reasons": [
        {
          "code": "GRADE_OUTCOME",
          "grade": "A",
          "message": "Surface grade A policy outcome: REVIEW"
        },
        {
          "code": "RULES_NOT_CONFIGURED",
          "message": "Quality rules not fully configured; routed to Quality Engineer"
        }
      ],
      "submitted_at": "2026-12-26T16:51:05.336294Z",
      "created_at": "2026-12-26T16:51:02.966800Z",
      "updated_at": "2026-12-26T16:51:05.354604Z",
      "machine": {
        "id": "186cedb8-8b43-43a7-8ae7-ae218a171eed",
        "code": "MLD-01",
        "name": "MLD Machine 01 [PLANT TO CONFIRM NAME]"
      },
      "part": {
        "id": "331aefa4-b549-480a-a6fa-f90cc76244e8",
        "part_number": "PN-CAP-24DDCC",
        "name": "Demo Capture Bracket",
        "revision_code": "B",
        "part_revision_id": "b918159d-5724-451a-8ec9-3f6c927f2879"
      },
      "inspector": {
        "id": "af7363d4-0176-4041-af9b-5069c8aad821",
        "full_name": "Demo Inspector",
        "username": "inspector01"
      },
      "machine_name": "MLD Machine 01 [PLANT TO CONFIRM NAME]",
      "inspector_name": "Demo Inspector",
      "area_name": "Moulding",
      "checkpoints": [],
      "barcodes": [],
      "photos": [],
      "reviews": []
    }
  ],
  "next_cursor": null,
  "has_more": false
}
```

### POST /api/v1/inspections/{inspection_id}/reviews
- Called: `POST /api/v1/inspections/a0960852-2501-498e-af67-5aede91bdf1d/reviews` · Role: Quality Engineer · Status: **200** · 302.0 ms

Request:
```json
{
  "action": "APPROVE",
  "comment": "Verified OK - API capture demo"
}
```

Real response:
```json
{
  "inspection_id": "a0960852-2501-498e-af67-5aede91bdf1d",
  "from_status": "UNDER_REVIEW",
  "to_status": "APPROVED",
  "review_id": "01968d2e-3ed0-497a-8198-2e6afc13bd0c",
  "revision_inspection_id": null
}
```

### POST /api/v1/inspections/{inspection_id}/close
- Called: `POST /api/v1/inspections/a0960852-2501-498e-af67-5aede91bdf1d/close` · Role: Quality Manager · Status: **200** · 225.2 ms

Request:
```json
{
  "action": "CLOSE",
  "comment": "Closing after approval - API capture demo"
}
```

Real response:
```json
{
  "inspection_id": "a0960852-2501-498e-af67-5aede91bdf1d",
  "from_status": "APPROVED",
  "to_status": "CLOSED",
  "review_id": "e6ca6197-776e-40ae-9dd1-15510984d265",
  "revision_inspection_id": null
}
```

## Notifications

### GET /api/v1/notifications
- Called: `GET /api/v1/notifications?limit=5` · Role: Inspector · Status: **200** · 175.3 ms

Request:
```json
(no body)
```

Real response:
```json
{
  "data": [
    {
      "id": "68f27ea1-6605-4bf6-84cc-648581341c05",
      "type": "REVIEW_UPDATED",
      "title": "FPA FPA-2026-000001: closed",
      "body": "Closing after approval - API capture demo",
      "entity_type": "inspection",
      "entity_id": "a0960852-2501-498e-af67-5aede91bdf1d",
      "is_read": false,
      "created_at": "2026-12-26T16:51:06.452033Z"
    },
    {
      "id": "83bbc4d4-90a6-4d6a-adbd-231c0e13ec4c",
      "type": "INSPECTION_APPROVED",
      "title": "FPA FPA-2026-000001: approved",
      "body": "Verified OK - API capture demo",
      "entity_type": "inspection",
      "entity_id": "a0960852-2501-498e-af67-5aede91bdf1d",
      "is_read": false,
      "created_at": "2026-12-26T16:51:06.148970Z"
    },
    {
      "id": "d5ec7f6a-390e-410e-8eba-8ce14ae0063c",
      "type": "INSPECTION_SUBMITTED",
      "title": "FPA FPA-2026-000001 submitted",
      "body": "Status calculated by system: UNDER_REVIEW",
      "entity_type": "inspection",
      "entity_id": "a0960852-2501-498e-af67-5aede91bdf1d",
      "is_read": false,
      "created_at": "2026-12-26T16:51:05.352700Z"
    }
  ],
  "next_cursor": null,
  "has_more": false
}
```

### GET /api/v1/notifications/unread-count
- Called: `GET /api/v1/notifications/unread-count` · Role: Inspector · Status: **200** · 216.5 ms

Request:
```json
(no body)
```

Real response:
```json
{
  "unread_count": 3
}
```

### POST /api/v1/notifications/{notification_id}/read
- Called: `POST /api/v1/notifications/68f27ea1-6605-4bf6-84cc-648581341c05/read` · Role: Inspector · Status: **200** · 128.5 ms

Request:
```json
{}
```

Real response:
```json
{
  "message": "Marked read"
}
```

### POST /api/v1/notifications/read-all
- Called: `POST /api/v1/notifications/read-all` · Role: Inspector · Status: **200** · 266.3 ms

Request:
```json
{}
```

Real response:
```json
{
  "message": "All notifications marked read"
}
```

### POST /api/v1/devices/push-token
- Called: `POST /api/v1/devices/push-token` · Role: Inspector · Status: **200** · 311.6 ms

Request:
```json
{
  "device_id": "demo-device-24ddcc",
  "push_token": "<redacted demo token>",
  "platform": "android"
}
```

Real response:
```json
{
  "message": "Push token registered (sandbox dispatch; no paid service)"
}
```

## Dashboard

### GET /api/v1/dashboard/summary
- Called: `GET /api/v1/dashboard/summary` · Role: Quality Manager · Status: **200** · 332.2 ms

Request:
```json
(no body)
```

Real response:
```json
{
  "total": 1,
  "by_status": {
    "DRAFT": 0,
    "PENDING": 0,
    "SUBMITTED": 0,
    "APPROVED": 0,
    "REJECTED": 0,
    "UNDER_REVIEW": 0,
    "CLOSED": 1
  },
  "approval_rate": null,
  "ok_vs_ng": {
    "OK": 0,
    "NG": 0
  },
  "by_area": [
    {
      "area_id": "f50102f1-6045-49d7-b44e-cb8cbb6b59f7",
      "code": "MOULDING",
      "name": "Moulding",
      "total": 1,
      "by_status": {
        "CLOSED": 1
      }
    },
    {
      "area_id": "ee20d641-e13e-48db-9682-a259132ccf43",
      "code": "ASSEMBLY_ONLINE",
      "name": "Assembly – Online Inspection",
      "total": 0,
      "by_status": {}
    },
    {
      "area_id": "7d6e413b-fc4f-4bfb-8071-319f3256a04f",
      "code": "FIREWALL",
      "name": "Firewall Inspection",
      "total": 0,
      "by_status": {}
    }
  ],
  "by_machine": [
    {
      "machine_code": "MLD-01",
      "total": 1,
      "by_status": {
        "CLOSED": 1
      }
    }
  ],
  "by_inspector": [
    {
      "inspector": "Demo Inspector",
      "total": 1,
      "by_status": {
        "CLOSED": 1
      }
    }
  ],
  "trend": [
    {
      "date": "2026-12-26",
      "total": 1,
      "by_status": {
        "CLOSED": 1
      }
    }
  ],
  "recent": [
    {
      "id": "a0960852-2501-498e-af67-5aede91bdf1d",
      "inspection_number": "FPA-2026-000001",
      "status": "CLOSED",
      "machine_code": "MLD-01",
      "inspector": "Demo Inspector",
      "created_at": "2026-12-26T16:51:02.966800Z"
    }
  ]
}
```

### GET /api/v1/dashboard/ng-pareto
- Called: `GET /api/v1/dashboard/ng-pareto` · Role: Quality Manager · Status: **200** · 157.8 ms

Request:
```json
(no body)
```

Real response:
```json
[]
```

### GET /api/v1/dashboard/aging
- Called: `GET /api/v1/dashboard/aging` · Role: Quality Manager · Status: **200** · 303.3 ms

Request:
```json
(no body)
```

Real response:
```json
[]
```

## Reports

### GET /api/v1/reports/catalog
- Called: `GET /api/v1/reports/catalog` · Role: Quality Manager · Status: **200** · 197.8 ms

Request:
```json
(no body)
```

Real response:
```json
[
  {
    "code": "R1",
    "name": "Individual FPA Inspection Report",
    "params": [
      "inspection_id"
    ]
  },
  {
    "code": "R2",
    "name": "Machine-wise Inspection Report",
    "params": [
      "machine_id",
      "date_from",
      "date_to"
    ]
  },
  {
    "code": "R3",
    "name": "Production Area Report",
    "params": [
      "area_id",
      "date_from",
      "date_to"
    ]
  },
  {
    "code": "R4",
    "name": "Part Number-wise Report",
    "params": [
      "part_number",
      "date_from",
      "date_to"
    ]
  },
  {
    "code": "R5",
    "name": "Barcode-wise Traceability Report",
    "params": [
      "barcode"
    ]
  },
  "... truncated: 5 more items (total 10)"
]
```

### POST /api/v1/reports/exports
- Called: `POST /api/v1/reports/exports` · Role: Quality Manager · Status: **201** · 406.2 ms

Request:
```json
{
  "report_code": "R7",
  "format": "EXCEL",
  "parameters": {}
}
```

Real response:
```json
{
  "id": "386254c3-6cd7-4c0e-bdf6-8bc98aa92bc9",
  "report_code": "R7",
  "format": "EXCEL",
  "parameters": {},
  "status": "COMPLETED",
  "size_bytes": 5466,
  "row_count": 1,
  "error_message": null,
  "created_at": "2026-12-26T16:51:10.679769Z"
}
```

### GET /api/v1/reports/exports
- Called: `GET /api/v1/reports/exports` · Role: Quality Manager · Status: **200** · 12.0 ms

Request:
```json
(no body)
```

Real response:
```json
[
  {
    "id": "386254c3-6cd7-4c0e-bdf6-8bc98aa92bc9",
    "report_code": "R7",
    "format": "EXCEL",
    "parameters": {},
    "status": "COMPLETED",
    "size_bytes": 5466,
    "row_count": 1,
    "error_message": null,
    "created_at": "2026-12-26T16:51:10.679769Z"
  }
]
```

### GET /api/v1/reports/exports/{export_id}
- Called: `GET /api/v1/reports/exports/386254c3-6cd7-4c0e-bdf6-8bc98aa92bc9` · Role: Quality Manager · Status: **200** · 12.3 ms

Request:
```json
(no body)
```

Real response:
```json
{
  "id": "386254c3-6cd7-4c0e-bdf6-8bc98aa92bc9",
  "report_code": "R7",
  "format": "EXCEL",
  "parameters": {},
  "status": "COMPLETED",
  "size_bytes": 5466,
  "row_count": 1,
  "error_message": null,
  "created_at": "2026-12-26T16:51:10.679769Z"
}
```

### GET /api/v1/reports/exports/{export_id}/download-url
- Called: `GET /api/v1/reports/exports/386254c3-6cd7-4c0e-bdf6-8bc98aa92bc9/download-url` · Role: Quality Manager · Status: **200** · 289.5 ms

Request:
```json
(no body)
```

Real response:
```json
{
  "url": "/api/v1/reports/exports/386254c3-6cd7-4c0e-bdf6-8bc98aa92bc9/download",
  "expires_in_seconds": 900
}
```

### GET /api/v1/reports/exports/{export_id}/download
- Called: `GET /api/v1/reports/exports/386254c3-6cd7-4c0e-bdf6-8bc98aa92bc9/download` · Role: Quality Manager · Status: **200** · 369.3 ms

Request:
```json
(no body)
```

Real response:
```json
{
  "_binary_response": true,
  "content_type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  "size_bytes": 5466,
  "sha256": "1b7e2e86c502361ff3f7f0028d826f6253d514254e4eafdbd53a01c5d876aea9",
  "first_bytes_hex": "504b030414000000080065869a5d46c7"
}
```

## Platform

### GET /api/v1/audit-logs
- Called: `GET /api/v1/audit-logs?limit=5` · Role: Administrator · Status: **200** · 224.9 ms

Request:
```json
(no body)
```

Real response:
```json
{
  "data": [
    {
      "id": "7a653c9a-700d-48ab-8404-5e82fe81a1a9",
      "actor_id": "f1be5669-457c-4ded-897e-e93e1ec0ecf1",
      "actor_role": "QUALITY_MANAGER",
      "action": "REPORT_DOWNLOADED",
      "entity_type": "report_export",
      "entity_id": "386254c3-6cd7-4c0e-bdf6-8bc98aa92bc9",
      "before": null,
      "after": null,
      "created_at": "2026-12-26T16:51:11.637085Z"
    },
    {
      "id": "5907b079-2f9a-4bb1-9271-538f2304e61a",
      "actor_id": "f1be5669-457c-4ded-897e-e93e1ec0ecf1",
      "actor_role": "QUALITY_MANAGER",
      "action": "REPORT_EXPORT_CREATED",
      "entity_type": "report_export",
      "entity_id": "386254c3-6cd7-4c0e-bdf6-8bc98aa92bc9",
      "before": null,
      "after": {
        "report_code": "R7",
        "format": "EXCEL",
        "status": "COMPLETED"
      },
      "created_at": "2026-12-26T16:51:11.041737Z"
    },
    {
      "id": "a28ffa25-cf0b-40e4-884f-d0f36553e2fe",
      "actor_id": "af7363d4-0176-4041-af9b-5069c8aad821",
      "actor_role": "INSPECTOR",
      "action": "INSPECTION_DRAFT_DELETED",
      "entity_type": "inspection",
      "entity_id": "194b4aa4-ef4b-4c16-b686-a415329e2850",
      "before": null,
      "after": null,
      "created_at": "2026-12-26T16:51:08.441655Z"
    },
    {
      "id": "49b0d7a9-aa3c-4871-b287-199b9d417127",
      "actor_id": "af7363d4-0176-4041-af9b-5069c8aad821",
      "actor_role": "INSPECTOR",
      "action": "INSPECTION_CREATED",
      "entity_type": "inspection",
      "entity_id": "194b4aa4-ef4b-4c16-b686-a415329e2850",
      "before": null,
      "after": {
        "machine": "MLD-01",
        "part": "PN-CAP-24DDCC"
      },
      "created_at": "2026-12-26T16:51:06.745869Z"
    },
    {
      "id": "43ebb44c-ea0f-40c3-aa19-685a899f8ffd",
      "actor_id": "f1be5669-457c-4ded-897e-e93e1ec0ecf1",
      "actor_role": "QUALITY_MANAGER",
      "action": "REVIEW_CLOSE",
      "entity_type": "inspection",
      "entity_id": "a0960852-2501-498e-af67-5aede91bdf1d",
      "before": {
        "status": "APPROVED"
      },
      "after": {
        "status": "CLOSED"
      },
      "created_at": "2026-12-26T16:51:06.461405Z"
    }
  ],
  "next_cursor": "MjAyNi0xMi0yNlQxNjo1MTowNi40NjE0MDV8NDNlYmI0NGMtZWEwZi00MGMzLWFhMTktNjg1YTg5OWY4ZmZk",
  "has_more": true
}
```

### GET /api/v1/settings
- Called: `GET /api/v1/settings` · Role: Administrator · Status: **200** · 186.0 ms

Request:
```json
(no body)
```

Real response:
```json
[
  {
    "key": "auth.lockout_minutes",
    "value": 15,
    "value_type": "INT",
    "description": "Lockout duration minutes"
  },
  {
    "key": "auth.lockout_threshold",
    "value": 5,
    "value_type": "INT",
    "description": "Failed logins before lockout"
  },
  {
    "key": "barcode.duplicate_policy",
    "value": "WARN",
    "value_type": "STRING",
    "description": "WARN | REVIEW | BLOCK"
  },
  {
    "key": "barcode.patterns",
    "value": {
      "INTERNAL": null,
      "EXTERNAL": null,
      "BIN_CARD": null
    },
    "value_type": "JSON",
    "description": "Per-type barcode regex; null = format check off (Quality configures)"
  },
  {
    "key": "company.name",
    "value": "",
    "value_type": "STRING",
    "description": "Company name for reports (configure)"
  },
  "... truncated: 6 more items (total 11)"
]
```

### PATCH /api/v1/settings/{key}
- Called: `PATCH /api/v1/settings/auth.lockout_minutes` · Role: Administrator · Status: **200** · 117.3 ms

Request:
```json
{
  "value": 15
}
```

Real response:
```json
{
  "key": "auth.lockout_minutes",
  "value": 15,
  "value_type": "INT",
  "description": "Lockout duration minutes"
}
```

### GET /api/v1/sync/reference-data
- Called: `GET /api/v1/sync/reference-data` · Role: Inspector · Status: **200** · 98.4 ms

Request:
```json
(no body)
```

Real response:
```json
{
  "synced_at": "2026-12-26T16:51:12.355276Z",
  "areas": [
    {
      "id": "f50102f1-6045-49d7-b44e-cb8cbb6b59f7",
      "code": "MOULDING",
      "name": "Moulding",
      "is_active": true,
      "sort_order": 0,
      "machine_count": 29
    },
    {
      "id": "ee20d641-e13e-48db-9682-a259132ccf43",
      "code": "ASSEMBLY_ONLINE",
      "name": "Assembly – Online Inspection",
      "is_active": true,
      "sort_order": 1,
      "machine_count": 7
    },
    {
      "id": "7d6e413b-fc4f-4bfb-8071-319f3256a04f",
      "code": "FIREWALL",
      "name": "Firewall Inspection",
      "is_active": true,
      "sort_order": 2,
      "machine_count": 5
    }
  ],
  "machines": [
    {
      "id": "2124d72b-9085-41d6-8c32-2ce45cf353dc",
      "code": "ASM-01",
      "name": "ASM Machine 01 [PLANT TO CONFIRM NAME]",
      "description": null,
      "is_active": true,
      "version": 1,
      "area": {
        "id": "ee20d641-e13e-48db-9682-a259132ccf43",
        "code": "ASSEMBLY_ONLINE",
        "name": "Assembly – Online Inspection",
        "is_active": true,
        "sort_order": 1,
        "machine_count": 0
      },
      "area_name": "Assembly – Online Inspection",
      "qr_payload": null,
      "qr_id": null
    },
    {
      "id": "ea33144f-fd6a-430a-8af3-5b7178d10533",
      "code": "ASM-02",
      "name": "ASM Machine 02 [PLANT TO CONFIRM NAME]",
      "description": null,
      "is_active": true,
      "version": 1,
      "area": {
        "id": "ee20d641-e13e-48db-9682-a259132ccf43",
        "code": "ASSEMBLY_ONLINE",
        "name": "Assembly – Online Inspection",
        "is_active": true,
        "sort_order": 1,
        "machine_count": 0
      },
      "area_name": "Assembly – Online Inspection",
      "qr_payload": null,
      "qr_id": null
    },
    {
      "id": "328d648d-268e-4bd4-8ddb-af7c2f089f1d",
      "code": "ASM-03",
      "name": "ASM Machine 03 [PLANT TO CONFIRM NAME]",
      "description": null,
      "is_active": true,
      "version": 1,
      "area": {
        "id": "ee20d641-e13e-48db-9682-a259132ccf43",
        "code": "ASSEMBLY_ONLINE",
        "name": "Assembly – Online Inspection",
        "is_active": true,
        "sort_order": 1,
        "machine_count": 0
      },
      "area_name": "Assembly – Online Inspection",
      "qr_payload": null,
      "qr_id": null
    },
    {
      "id": "7eaaa802-73fe-4cf1-b5ee-7819f593e306",
      "code": "ASM-04",
      "name": "ASM Machine 04 [PLANT TO CONFIRM NAME]",
      "description": null,
      "is_active": true,
      "version": 1,
      "area": {
        "id": "ee20d641-e13e-48db-9682-a259132ccf43",
        "code": "ASSEMBLY_ONLINE",
        "name": "Assembly – Online Inspection",
        "is_active": true,
        "sort_order": 1,
        "machine_count": 0
      },
      "area_name": "Assembly – Online Inspection",
      "qr_payload": null,
      "qr_id": null
    },
    {
      "id": "0bae418c-96e7-453b-93e4-d077dc84aeef",
      "code": "ASM-05",
      "name": "ASM Machine 05 [PLANT TO CONFIRM NAME]",
      "description": null,
      "is_active": true,
      "version": 1,
      "area": {
        "id": "ee20d641-e13e-48db-9682-a259132ccf43",
        "code": "ASSEMBLY_ONLINE",
        "name": "Assembly – Online Inspection",
        "is_active": true,
        "sort_order": 1,
        "machine_count": 0
      },
      "area_name": "Assembly – Online Inspection",
      "qr_payload": null,
      "qr_id": null
    },
    "... truncated: 36 more items (total 41)"
  ],
  "parts": [
    {
      "id": "331aefa4-b549-480a-a6fa-f90cc76244e8",
      "part_number": "PN-CAP-24DDCC",
      "name": "Demo Capture Bracket",
      "description": "Updated during API capture",
      "is_active": true,
      "version": 2,
      "revisions": [
        {
          "id": "f3f578bd-66d4-4b9f-9204-4cb98229fe78",
          "revision_code": "A",
          "is_current": false
        },
        {
          "id": "b918159d-5724-451a-8ec9-3f6c927f2879",
          "revision_code": "B",
          "is_current": true
        }
      ]
    }
  ],
  "grades": [
    {
      "id": "f972511a-d732-4b48-9ed7-23daa58181c6",
      "code": "A",
      "label": "Grade A",
      "description": "Grade A reference (demo)",
      "sort_order": 0,
      "is_active": true,
      "reference_photos": []
    },
    {
      "id": "1bf72e04-38e4-4e39-89da-1aca0c54b855",
      "code": "B",
      "label": "Grade B",
      "description": null,
      "sort_order": 1,
      "is_active": true,
      "reference_photos": []
    },
    {
      "id": "f8f11f01-dd9a-4239-8fad-4d87e3190f6c",
      "code": "C",
      "label": "Grade C",
      "description": null,
      "sort_order": 2,
      "is_active": true,
      "reference_photos": []
    }
  ],
  "templates": [
    {
      "id": "02b1d320-7a6b-4a8c-9043-b2e8f7dddd30",
      "code": "GLOBAL-FPA",
      "name": "Global FPA Template",
      "area_id": null,
      "part_id": null,
      "published_version": {
        "id": "1ff99e5f-caa0-4c89-b30e-f9e2ea33b759",
        "template_id": "02b1d320-7a6b-4a8c-9043-b2e8f7dddd30",
        "version_number": 1,
        "status": "PUBLISHED",
        "rule_set": {
          "ng_policy": "REVIEW",
          "grade_policy": {
            "A": "REVIEW",
            "B": "REVIEW",
            "C": "REVIEW"
          },
          "barcode_policy": {
            "invalid_format": "BLOCK",
            "duplicate": "WARN"
          },
          "required_photo_policy": "BLOCK",
          "auto_close_approved": false,
          "rules_configured": false
        },
        "rule_set_version": 1,
        "change_note": "Seeded: manual-review rules until Quality configures",
        "checkpoints": [
          {
            "id": "4505b14a-7d08-484a-be99-ec22c2b53db4",
            "checkpoint_id": "8e666a24-c7d4-42d6-a03a-6f23033774a3",
            "code": "CP-01",
            "label": "Checkpoint CP-01 [QE TO CONFIGURE]",
            "instruction": null,
            "acceptance_criteria": null,
            "result_type": "PASS_FAIL",
            "is_required": true,
            "is_enabled": false,
            "sort_order": 1,
            "numeric_min": null,
            "numeric_max": null,
            "unit": null,
            "select_options": null,
            "ng_values": [
              "NG"
            ],
            "photo_required": false,
            "config": {}
          },
          {
            "id": "58835c0b-db0a-4e97-897c-50133b3bc496",
            "checkpoint_id": "86485447-1dbf-4129-a907-737769985883",
            "code": "CP-02",
            "label": "Checkpoint CP-02 [QE TO CONFIGURE]",
            "instruction": null,
            "acceptance_criteria": null,
            "result_type": "PASS_FAIL",
            "is_required": true,
            "is_enabled": false,
            "sort_order": 2,
            "numeric_min": null,
            "numeric_max": null,
            "unit": null,
            "select_options": null,
            "ng_values": [
              "NG"
            ],
            "photo_required": false,
            "config": {}
          },
          {
            "id": "4a94b44a-e84b-424e-9bbf-18c0f2da887a",
            "checkpoint_id": "784fec2a-1e4c-4806-bc1d-8ea7074f0e69",
            "code": "CP-03",
            "label": "Checkpoint CP-03 [QE TO CONFIGURE]",
            "instruction": null,
            "acceptance_criteria": null,
            "result_type": "PASS_FAIL",
            "is_required": true,
            "is_enabled": false,
            "sort_order": 3,
            "numeric_min": null,
            "numeric_max": null,
            "unit": null,
            "select_options": null,
            "ng_values": [
              "NG"
            ],
            "photo_required": false,
            "config": {}
          },
          {
            "id": "7aab2f88-ae69-4bdf-9496-411d3d2a9d1e",
            "checkpoint_id": "fe018e50-a261-43ef-a3a9-8c6066ac8322",
            "code": "CP-04",
            "label": "Checkpoint CP-04 [QE TO CONFIGURE]",
            "instruction": null,
            "acceptance_criteria": null,
            "result_type": "PASS_FAIL",
            "is_required": true,
            "is_enabled": false,
            "sort_order": 4,
            "numeric_min": null,
            "numeric_max": null,
            "unit": null,
            "select_options": null,
            "ng_values": [
              "NG"
            ],
            "photo_required": false,
            "config": {}
          },
          {
            "id": "32675045-6f4a-4290-af21-2b9eeddd3d16",
            "checkpoint_id": "ed318f18-51c3-4d4d-9686-ddf8a055a862",
            "code": "CP-05",
            "label": "Checkpoint CP-05 [QE TO CONFIGURE]",
            "instruction": null,
            "acceptance_criteria": null,
            "result_type": "PASS_FAIL",
            "is_required": true,
            "is_enabled": false,
            "sort_order": 5,
            "numeric_min": null,
            "numeric_max": null,
            "unit": null,
            "select_options": null,
            "ng_values": [
              "NG"
            ],
            "photo_required": false,
            "config": {}
          },
          "... truncated: 15 more items (total 20)"
        ]
      }
    }
  ]
}
```

### POST /api/v1/sync/sessions
- Called: `POST /api/v1/sync/sessions` · Role: Inspector · Status: **200** · 101.7 ms

Request:
```json
{
  "device_id": "demo-device-24ddcc",
  "app_version": "1.0.0-demo",
  "platform": "android",
  "operations_applied": 1,
  "operations_failed": 0,
  "conflicts": 0
}
```

Real response:
```json
{
  "message": "Sync session recorded"
}
```

### GET /api/v1/health
- Called: `GET /api/v1/health` · Role: Public/no auth · Status: **200** · 6.7 ms

Request:
```json
(no body)
```

Real response:
```json
{
  "status": "ok",
  "service": "digital-fpa-api",
  "version": "1.0.0"
}
```

### GET /api/v1/ready
- Called: `GET /api/v1/ready` · Role: Public/no auth · Status: **200** · 69.0 ms

Request:
```json
(no body)
```

Real response:
```json
{
  "status": "ready",
  "service": "digital-fpa-api",
  "version": "1.0.0"
}
```

## Quality Intelligence

### GET /api/v1/intelligence/dashboard
- Called: `GET /api/v1/intelligence/dashboard` · Role: Quality Manager · Status: **200** · 174.1 ms

Request:
```json
(no body)
```

Real response:
```json
{
  "active_alerts": 1,
  "alerts_by_severity": {
    "MEDIUM": 1
  },
  "escalated_alerts": 0,
  "machine_wise_repeated_defects": [
    {
      "machine_code": "MLD-01",
      "open_alerts": 1,
      "repeat_ng_count": 4
    }
  ],
  "most_frequent_ng_checkpoints": [
    {
      "checkpoint_code": "CP-01",
      "ng_count": 4
    }
  ],
  "unresolved_patterns": [
    {
      "id": "c8483201-5c5e-474b-b2f7-5c3edd5d2d6c",
      "scope": "MACHINE",
      "machine_code": "MLD-01",
      "area_code": "MOULDING",
      "checkpoint_code": "CP-01",
      "total_ng_count": 4,
      "last_seen_at": "2026-12-26 16:51:17.483287+00:00"
    }
  ],
  "historical_trends": [
    {
      "date": "2026-12-20",
      "inspections_with_ng": 0,
      "alerts_raised": 0
    },
    {
      "date": "2026-12-21",
      "inspections_with_ng": 0,
      "alerts_raised": 0
    },
    {
      "date": "2026-12-22",
      "inspections_with_ng": 0,
      "alerts_raised": 0
    },
    {
      "date": "2026-12-23",
      "inspections_with_ng": 0,
      "alerts_raised": 0
    },
    {
      "date": "2026-12-24",
      "inspections_with_ng": 0,
      "alerts_raised": 0
    },
    "... truncated: 2 more items (total 7)"
  ],
  "window_days": 7
}
```

### GET /api/v1/intelligence/defect-history
- Called: `GET /api/v1/intelligence/defect-history` · Role: Quality Manager · Status: **200** · 33.4 ms

Request:
```json
(no body)
```

Real response:
```json
[
  {
    "inspection_id": "8ab22010-d7a8-4ec4-a2bc-9c43de95b29b",
    "inspection_number": "FPA-2026-000005",
    "status": "UNDER_REVIEW",
    "machine_code": "MLD-01",
    "area_code": "MOULDING",
    "checkpoint_code": "CP-01",
    "remark": "DEMO repeat defect",
    "submitted_at": "2026-12-26T16:51:17.483287"
  },
  {
    "inspection_id": "b4003ee7-0378-4d0c-a59e-25298d5415df",
    "inspection_number": "FPA-2026-000004",
    "status": "UNDER_REVIEW",
    "machine_code": "MLD-01",
    "area_code": "MOULDING",
    "checkpoint_code": "CP-01",
    "remark": "DEMO repeat defect",
    "submitted_at": "2026-12-26T16:51:16.470166"
  },
  {
    "inspection_id": "af44d3b2-fdf7-474a-8fe3-9280219de3ba",
    "inspection_number": "FPA-2026-000003",
    "status": "UNDER_REVIEW",
    "machine_code": "MLD-01",
    "area_code": "MOULDING",
    "checkpoint_code": "CP-01",
    "remark": "DEMO repeat defect",
    "submitted_at": "2026-12-26T16:51:15.353494"
  },
  {
    "inspection_id": "d37d6f58-d028-4c00-92b3-9938c9259081",
    "inspection_number": "FPA-2026-000002",
    "status": "UNDER_REVIEW",
    "machine_code": "MLD-01",
    "area_code": "MOULDING",
    "checkpoint_code": "CP-01",
    "remark": "DEMO repeat defect",
    "submitted_at": "2026-12-26T16:51:14.360565"
  }
]
```

### POST /api/v1/intelligence/alerts/run-detection
- Called: `POST /api/v1/intelligence/alerts/run-detection` · Role: Quality Engineer · Status: **200** · 172.4 ms

Request:
```json
{}
```

Real response:
```json
{
  "config_version": 1,
  "window_hours": 8,
  "alerts_created": [],
  "alerts_updated": [
    {
      "id": "f0e2e082-a8df-47f3-aba4-ba96e2694f9f",
      "pattern_id": "c8483201-5c5e-474b-b2f7-5c3edd5d2d6c",
      "scope": "MACHINE",
      "machine_id": "186cedb8-8b43-43a7-8ae7-ae218a171eed",
      "machine_code": "MLD-01",
      "area_id": "f50102f1-6045-49d7-b44e-cb8cbb6b59f7",
      "area_code": "MOULDING",
      "area_name": "Moulding",
      "checkpoint_id": "8e666a24-c7d4-42d6-a03a-6f23033774a3",
      "checkpoint_code": "CP-01",
      "trigger": "REPEAT_COUNT",
      "severity": "MEDIUM",
      "status": "OPEN",
      "repeat_count": 4,
      "threshold_count": 3,
      "window_hours": 8,
      "window_start": "2026-12-26T08:51:17.543749Z",
      "window_end": "2026-12-26T16:51:17.543749Z",
      "config_version": 1,
      "responsible_user_id": null,
      "responsible_role": "QUALITY_ENGINEER",
      "escalation_deadline": "2026-12-26T20:51:16.540968Z",
      "escalated_at": null,
      "acknowledged_by": null,
      "acknowledged_at": null,
      "resolution_remarks": null,
      "resolved_by": null,
      "resolved_at": null,
      "closed_at": null,
      "evidence": {
        "previous_window_ng_count": 0,
        "surge": false,
        "first_ng_at": "2026-12-26 16:51:14.360565+00:00",
        "last_ng_at": "2026-12-26 16:51:17.483287+00:00"
      },
      "version": 2,
      "created_at": "2026-12-26T16:51:16.636481Z",
      "updated_at": "2026-12-26T16:51:17.557551Z"
    }
  ],
  "auto_escalated": 0
}
```

### POST /api/v1/intelligence/alerts/escalate-overdue
- Called: `POST /api/v1/intelligence/alerts/escalate-overdue` · Role: Quality Engineer · Status: **200** · 14.4 ms

Request:
```json
{}
```

Real response:
```json
{
  "auto_escalated": []
}
```

### GET /api/v1/intelligence/alerts
- Called: `GET /api/v1/intelligence/alerts` · Role: Quality Manager · Status: **200** · 97.9 ms

Request:
```json
(no body)
```

Real response:
```json
[
  {
    "id": "f0e2e082-a8df-47f3-aba4-ba96e2694f9f",
    "pattern_id": "c8483201-5c5e-474b-b2f7-5c3edd5d2d6c",
    "scope": "MACHINE",
    "machine_id": "186cedb8-8b43-43a7-8ae7-ae218a171eed",
    "machine_code": "MLD-01",
    "area_id": "f50102f1-6045-49d7-b44e-cb8cbb6b59f7",
    "area_code": "MOULDING",
    "area_name": "Moulding",
    "checkpoint_id": "8e666a24-c7d4-42d6-a03a-6f23033774a3",
    "checkpoint_code": "CP-01",
    "trigger": "REPEAT_COUNT",
    "severity": "MEDIUM",
    "status": "OPEN",
    "repeat_count": 4,
    "threshold_count": 3,
    "window_hours": 8,
    "window_start": "2026-12-26T08:51:17.543749Z",
    "window_end": "2026-12-26T16:51:17.543749Z",
    "config_version": 1,
    "responsible_user_id": null,
    "responsible_role": "QUALITY_ENGINEER",
    "escalation_deadline": "2026-12-26T20:51:16.540968Z",
    "escalated_at": null,
    "acknowledged_by": null,
    "acknowledged_at": null,
    "resolution_remarks": null,
    "resolved_by": null,
    "resolved_at": null,
    "closed_at": null,
    "evidence": {
      "previous_window_ng_count": 0,
      "surge": false,
      "first_ng_at": "2026-12-26 16:51:14.360565+00:00",
      "last_ng_at": "2026-12-26 16:51:17.483287+00:00"
    },
    "version": 2,
    "created_at": "2026-12-26T16:51:16.636481Z",
    "updated_at": "2026-12-26T16:51:17.557551Z"
  }
]
```

### GET /api/v1/intelligence/alerts/{alert_id}
- Called: `GET /api/v1/intelligence/alerts/f0e2e082-a8df-47f3-aba4-ba96e2694f9f` · Role: Quality Manager · Status: **200** · 119.3 ms

Request:
```json
(no body)
```

Real response:
```json
{
  "id": "f0e2e082-a8df-47f3-aba4-ba96e2694f9f",
  "pattern_id": "c8483201-5c5e-474b-b2f7-5c3edd5d2d6c",
  "scope": "MACHINE",
  "machine_id": "186cedb8-8b43-43a7-8ae7-ae218a171eed",
  "machine_code": "MLD-01",
  "area_id": "f50102f1-6045-49d7-b44e-cb8cbb6b59f7",
  "area_code": "MOULDING",
  "area_name": "Moulding",
  "checkpoint_id": "8e666a24-c7d4-42d6-a03a-6f23033774a3",
  "checkpoint_code": "CP-01",
  "trigger": "REPEAT_COUNT",
  "severity": "MEDIUM",
  "status": "OPEN",
  "repeat_count": 4,
  "threshold_count": 3,
  "window_hours": 8,
  "window_start": "2026-12-26T08:51:17.543749Z",
  "window_end": "2026-12-26T16:51:17.543749Z",
  "config_version": 1,
  "responsible_user_id": null,
  "responsible_role": "QUALITY_ENGINEER",
  "escalation_deadline": "2026-12-26T20:51:16.540968Z",
  "escalated_at": null,
  "acknowledged_by": null,
  "acknowledged_at": null,
  "resolution_remarks": null,
  "resolved_by": null,
  "resolved_at": null,
  "closed_at": null,
  "evidence": {
    "previous_window_ng_count": 0,
    "surge": false,
    "first_ng_at": "2026-12-26 16:51:14.360565+00:00",
    "last_ng_at": "2026-12-26 16:51:17.483287+00:00"
  },
  "version": 2,
  "created_at": "2026-12-26T16:51:16.636481Z",
  "updated_at": "2026-12-26T16:51:17.557551Z",
  "acknowledgements": []
}
```

### POST /api/v1/intelligence/alerts/{alert_id}/acknowledge
- Called: `POST /api/v1/intelligence/alerts/f0e2e082-a8df-47f3-aba4-ba96e2694f9f/acknowledge` · Role: Quality Engineer · Status: **200** · 196.3 ms

Request:
```json
{
  "remarks": "Acknowledged - API capture demo"
}
```

Real response:
```json
{
  "id": "f0e2e082-a8df-47f3-aba4-ba96e2694f9f",
  "pattern_id": "c8483201-5c5e-474b-b2f7-5c3edd5d2d6c",
  "scope": "MACHINE",
  "machine_id": "186cedb8-8b43-43a7-8ae7-ae218a171eed",
  "machine_code": "MLD-01",
  "area_id": "f50102f1-6045-49d7-b44e-cb8cbb6b59f7",
  "area_code": "MOULDING",
  "area_name": "Moulding",
  "checkpoint_id": "8e666a24-c7d4-42d6-a03a-6f23033774a3",
  "checkpoint_code": "CP-01",
  "trigger": "REPEAT_COUNT",
  "severity": "MEDIUM",
  "status": "ACKNOWLEDGED",
  "repeat_count": 4,
  "threshold_count": 3,
  "window_hours": 8,
  "window_start": "2026-12-26T08:51:17.543749Z",
  "window_end": "2026-12-26T16:51:17.543749Z",
  "config_version": 1,
  "responsible_user_id": null,
  "responsible_role": "QUALITY_ENGINEER",
  "escalation_deadline": "2026-12-26T20:51:16.540968Z",
  "escalated_at": null,
  "acknowledged_by": "5d617e18-8c76-4ee3-94b5-137b366b1695",
  "acknowledged_at": "2026-12-26T16:51:18.266622Z",
  "resolution_remarks": null,
  "resolved_by": null,
  "resolved_at": null,
  "closed_at": null,
  "evidence": {
    "previous_window_ng_count": 0,
    "surge": false,
    "first_ng_at": "2026-12-26 16:51:14.360565+00:00",
    "last_ng_at": "2026-12-26 16:51:17.483287+00:00"
  },
  "version": 3,
  "created_at": "2026-12-26T16:51:16.636481Z",
  "updated_at": "2026-12-26T16:51:18.332996Z"
}
```

### POST /api/v1/intelligence/alerts/{alert_id}/assign
- Called: `POST /api/v1/intelligence/alerts/f0e2e082-a8df-47f3-aba4-ba96e2694f9f/assign` · Role: Quality Manager · Status: **200** · 187.6 ms

Request:
```json
{
  "remarks": "Assigning - API capture demo"
}
```

Real response:
```json
{
  "id": "f0e2e082-a8df-47f3-aba4-ba96e2694f9f",
  "pattern_id": "c8483201-5c5e-474b-b2f7-5c3edd5d2d6c",
  "scope": "MACHINE",
  "machine_id": "186cedb8-8b43-43a7-8ae7-ae218a171eed",
  "machine_code": "MLD-01",
  "area_id": "f50102f1-6045-49d7-b44e-cb8cbb6b59f7",
  "area_code": "MOULDING",
  "area_name": "Moulding",
  "checkpoint_id": "8e666a24-c7d4-42d6-a03a-6f23033774a3",
  "checkpoint_code": "CP-01",
  "trigger": "REPEAT_COUNT",
  "severity": "MEDIUM",
  "status": "ACKNOWLEDGED",
  "repeat_count": 4,
  "threshold_count": 3,
  "window_hours": 8,
  "window_start": "2026-12-26T08:51:17.543749Z",
  "window_end": "2026-12-26T16:51:17.543749Z",
  "config_version": 1,
  "responsible_user_id": null,
  "responsible_role": "QUALITY_ENGINEER",
  "escalation_deadline": "2026-12-26T20:51:16.540968Z",
  "escalated_at": null,
  "acknowledged_by": "5d617e18-8c76-4ee3-94b5-137b366b1695",
  "acknowledged_at": "2026-12-26T16:51:18.266622Z",
  "resolution_remarks": null,
  "resolved_by": null,
  "resolved_at": null,
  "closed_at": null,
  "evidence": {
    "previous_window_ng_count": 0,
    "surge": false,
    "first_ng_at": "2026-12-26 16:51:14.360565+00:00",
    "last_ng_at": "2026-12-26 16:51:17.483287+00:00"
  },
  "version": 4,
  "created_at": "2026-12-26T16:51:16.636481Z",
  "updated_at": "2026-12-26T16:51:18.474037Z"
}
```

### POST /api/v1/intelligence/alerts/{alert_id}/escalate
- Called: `POST /api/v1/intelligence/alerts/f0e2e082-a8df-47f3-aba4-ba96e2694f9f/escalate` · Role: Quality Engineer · Status: **200** · 109.2 ms

Request:
```json
{
  "remarks": "Escalating - API capture demo"
}
```

Real response:
```json
{
  "id": "f0e2e082-a8df-47f3-aba4-ba96e2694f9f",
  "pattern_id": "c8483201-5c5e-474b-b2f7-5c3edd5d2d6c",
  "scope": "MACHINE",
  "machine_id": "186cedb8-8b43-43a7-8ae7-ae218a171eed",
  "machine_code": "MLD-01",
  "area_id": "f50102f1-6045-49d7-b44e-cb8cbb6b59f7",
  "area_code": "MOULDING",
  "area_name": "Moulding",
  "checkpoint_id": "8e666a24-c7d4-42d6-a03a-6f23033774a3",
  "checkpoint_code": "CP-01",
  "trigger": "REPEAT_COUNT",
  "severity": "MEDIUM",
  "status": "ESCALATED",
  "repeat_count": 4,
  "threshold_count": 3,
  "window_hours": 8,
  "window_start": "2026-12-26T08:51:17.543749Z",
  "window_end": "2026-12-26T16:51:17.543749Z",
  "config_version": 1,
  "responsible_user_id": null,
  "responsible_role": "QUALITY_ENGINEER",
  "escalation_deadline": "2026-12-26T20:51:16.540968Z",
  "escalated_at": "2026-12-26T16:51:18.574650Z",
  "acknowledged_by": "5d617e18-8c76-4ee3-94b5-137b366b1695",
  "acknowledged_at": "2026-12-26T16:51:18.266622Z",
  "resolution_remarks": null,
  "resolved_by": null,
  "resolved_at": null,
  "closed_at": null,
  "evidence": {
    "previous_window_ng_count": 0,
    "surge": false,
    "first_ng_at": "2026-12-26 16:51:14.360565+00:00",
    "last_ng_at": "2026-12-26 16:51:17.483287+00:00"
  },
  "version": 5,
  "created_at": "2026-12-26T16:51:16.636481Z",
  "updated_at": "2026-12-26T16:51:18.655753Z"
}
```

### POST /api/v1/intelligence/alerts/{alert_id}/resolve
- Called: `POST /api/v1/intelligence/alerts/f0e2e082-a8df-47f3-aba4-ba96e2694f9f/resolve` · Role: Quality Engineer · Status: **200** · 175.7 ms

Request:
```json
{
  "remarks": "Resolved - API capture demo"
}
```

Real response:
```json
{
  "id": "f0e2e082-a8df-47f3-aba4-ba96e2694f9f",
  "pattern_id": "c8483201-5c5e-474b-b2f7-5c3edd5d2d6c",
  "scope": "MACHINE",
  "machine_id": "186cedb8-8b43-43a7-8ae7-ae218a171eed",
  "machine_code": "MLD-01",
  "area_id": "f50102f1-6045-49d7-b44e-cb8cbb6b59f7",
  "area_code": "MOULDING",
  "area_name": "Moulding",
  "checkpoint_id": "8e666a24-c7d4-42d6-a03a-6f23033774a3",
  "checkpoint_code": "CP-01",
  "trigger": "REPEAT_COUNT",
  "severity": "MEDIUM",
  "status": "RESOLVED",
  "repeat_count": 4,
  "threshold_count": 3,
  "window_hours": 8,
  "window_start": "2026-12-26T08:51:17.543749Z",
  "window_end": "2026-12-26T16:51:17.543749Z",
  "config_version": 1,
  "responsible_user_id": null,
  "responsible_role": "QUALITY_ENGINEER",
  "escalation_deadline": "2026-12-26T20:51:16.540968Z",
  "escalated_at": "2026-12-26T16:51:18.574650Z",
  "acknowledged_by": "5d617e18-8c76-4ee3-94b5-137b366b1695",
  "acknowledged_at": "2026-12-26T16:51:18.266622Z",
  "resolution_remarks": "Resolved - API capture demo",
  "resolved_by": "5d617e18-8c76-4ee3-94b5-137b366b1695",
  "resolved_at": "2026-12-26T16:51:18.763050Z",
  "closed_at": null,
  "evidence": {
    "previous_window_ng_count": 0,
    "surge": false,
    "first_ng_at": "2026-12-26 16:51:14.360565+00:00",
    "last_ng_at": "2026-12-26 16:51:17.483287+00:00"
  },
  "version": 6,
  "created_at": "2026-12-26T16:51:16.636481Z",
  "updated_at": "2026-12-26T16:51:18.776218Z"
}
```

### POST /api/v1/intelligence/alerts/{alert_id}/close
- Called: `POST /api/v1/intelligence/alerts/f0e2e082-a8df-47f3-aba4-ba96e2694f9f/close` · Role: Quality Manager · Status: **200** · 99.1 ms

Request:
```json
{
  "remarks": "Closed - API capture demo"
}
```

Real response:
```json
{
  "id": "f0e2e082-a8df-47f3-aba4-ba96e2694f9f",
  "pattern_id": "c8483201-5c5e-474b-b2f7-5c3edd5d2d6c",
  "scope": "MACHINE",
  "machine_id": "186cedb8-8b43-43a7-8ae7-ae218a171eed",
  "machine_code": "MLD-01",
  "area_id": "f50102f1-6045-49d7-b44e-cb8cbb6b59f7",
  "area_code": "MOULDING",
  "area_name": "Moulding",
  "checkpoint_id": "8e666a24-c7d4-42d6-a03a-6f23033774a3",
  "checkpoint_code": "CP-01",
  "trigger": "REPEAT_COUNT",
  "severity": "MEDIUM",
  "status": "CLOSED",
  "repeat_count": 4,
  "threshold_count": 3,
  "window_hours": 8,
  "window_start": "2026-12-26T08:51:17.543749Z",
  "window_end": "2026-12-26T16:51:17.543749Z",
  "config_version": 1,
  "responsible_user_id": null,
  "responsible_role": "QUALITY_ENGINEER",
  "escalation_deadline": "2026-12-26T20:51:16.540968Z",
  "escalated_at": "2026-12-26T16:51:18.574650Z",
  "acknowledged_by": "5d617e18-8c76-4ee3-94b5-137b366b1695",
  "acknowledged_at": "2026-12-26T16:51:18.266622Z",
  "resolution_remarks": "Closed - API capture demo",
  "resolved_by": "5d617e18-8c76-4ee3-94b5-137b366b1695",
  "resolved_at": "2026-12-26T16:51:18.763050Z",
  "closed_at": "2026-12-26T16:51:18.870468Z",
  "evidence": {
    "previous_window_ng_count": 0,
    "surge": false,
    "first_ng_at": "2026-12-26 16:51:14.360565+00:00",
    "last_ng_at": "2026-12-26 16:51:17.483287+00:00"
  },
  "version": 7,
  "created_at": "2026-12-26T16:51:16.636481Z",
  "updated_at": "2026-12-26T16:51:18.936439Z"
}
```

### GET /api/v1/intelligence/alert-config
- Called: `GET /api/v1/intelligence/alert-config` · Role: Quality Manager · Status: **200** · 99.7 ms

Request:
```json
(no body)
```

Real response:
```json
{
  "version": 1,
  "is_demo": true,
  "min_repeat_count": 3,
  "window_hours": 8,
  "severity_thresholds": {
    "LOW": 3,
    "MEDIUM": 4,
    "HIGH": 6,
    "CRITICAL": 9
  },
  "escalation_hours": 4,
  "surge_multiplier": 2.0,
  "surge_min_count": 3,
  "area_detection_enabled": true,
  "responsible_role": "QUALITY_ENGINEER",
  "note": "DEMO proposed thresholds — Quality must configure official values.",
  "disclaimer": "Configured thresholds — not official factory defect limits."
}
```

### PUT /api/v1/intelligence/alert-config
- Called: `PUT /api/v1/intelligence/alert-config` · Role: Quality Manager · Status: **200** · 97.4 ms

Request:
```json
{
  "min_repeat_count": 3,
  "window_hours": 8,
  "severity_thresholds": {
    "LOW": 3,
    "MEDIUM": 4,
    "HIGH": 6,
    "CRITICAL": 9
  },
  "escalation_hours": 4,
  "surge_multiplier": 2.0,
  "surge_min_count": 3,
  "area_detection_enabled": true,
  "responsible_role": "QUALITY_ENGINEER",
  "note": "API capture - values unchanged"
}
```

Real response:
```json
{
  "version": 2,
  "is_demo": false,
  "min_repeat_count": 3,
  "window_hours": 8,
  "severity_thresholds": {
    "LOW": 3,
    "MEDIUM": 4,
    "HIGH": 6,
    "CRITICAL": 9
  },
  "escalation_hours": 4,
  "surge_multiplier": 2.0,
  "surge_min_count": 3,
  "area_detection_enabled": true,
  "responsible_role": "QUALITY_ENGINEER",
  "note": "API capture - values unchanged",
  "disclaimer": "Configured thresholds — not official factory defect limits."
}
```

### GET /api/v1/intelligence/machine-health
- Called: `GET /api/v1/intelligence/machine-health?period_type=WEEKLY` · Role: Quality Manager · Status: **200** · 2602.8 ms

Request:
```json
(no body)
```

Real response:
```json
{
  "period_type": "WEEKLY",
  "disclaimer": "Quality-health indicator based on available inspection records. Proposed bands/weights, not official company quality standards and not a certified predictive-maintenance result.",
  "ranking": [
    {
      "id": "c408d715-5586-4f19-8303-c68cf7a94c6a",
      "machine_id": "186cedb8-8b43-43a7-8ae7-ae218a171eed",
      "machine_code": "MLD-01",
      "machine_name": "MLD Machine 01 [PLANT TO CONFIRM NAME]",
      "area_id": "f50102f1-6045-49d7-b44e-cb8cbb6b59f7",
      "area_code": "MOULDING",
      "period_type": "WEEKLY",
      "period_start": "2026-12-19T00:00:00Z",
      "period_end": "2026-12-26T16:51:19.862084Z",
      "score": 65.2,
      "category": "NEEDS_ATTENTION",
      "data_sufficiency": "SUFFICIENT",
      "inspection_count": 5,
      "components": {
        "rejection_rate": {
          "weight": 0.4,
          "score": 100.0,
          "rejected": 0,
          "total": 5,
          "rate": 0.0
        },
        "repeat_defect_frequency": {
          "weight": 0.3,
          "score": 0.0,
          "repeat_events": 3,
          "ng_total": 4
        },
        "ng_checkpoint_severity": {
          "weight": 0.2,
          "score": 76.0,
          "distinct_ng_checkpoints": 1,
          "worst_checkpoint_ng_count": 4
        },
        "unresolved_alerts": {
          "weight": 0.1,
          "score": 100.0,
          "open_alerts": 0
        }
      },
      "explanation": [
        "Repeated NG at Checkpoint CP-01 (4 times in period)"
      ],
      "config_version": 1,
      "computed_at": "2026-12-26T16:51:19.862084Z",
      "disclaimer": "Quality-health indicator based on available inspection records. Proposed bands/weights, not official company quality standards and not a certified predictive-maintenance result."
    },
    {
      "id": "a20da185-d64e-4efe-a3e2-2e44ede815e0",
      "machine_id": "2124d72b-9085-41d6-8c32-2ce45cf353dc",
      "machine_code": "ASM-01",
      "machine_name": "ASM Machine 01 [PLANT TO CONFIRM NAME]",
      "area_id": "ee20d641-e13e-48db-9682-a259132ccf43",
      "area_code": "ASSEMBLY_ONLINE",
      "period_type": "WEEKLY",
      "period_start": "2026-12-19T00:00:00Z",
      "period_end": "2026-12-26T16:51:19.243963Z",
      "score": null,
      "category": "INSUFFICIENT_DATA",
      "data_sufficiency": "INSUFFICIENT",
      "inspection_count": 0,
      "components": {},
      "explanation": [
        "Only 0 submitted inspection(s) in period; minimum 5 required — machine is NOT classified healthy on insufficient data."
      ],
      "config_version": 1,
      "computed_at": "2026-12-26T16:51:19.243963Z",
      "disclaimer": "Quality-health indicator based on available inspection records. Proposed bands/weights, not official company quality standards and not a certified predictive-maintenance result."
    },
    {
      "id": "93db8146-b266-462e-b743-d48b07ac6d7e",
      "machine_id": "ea33144f-fd6a-430a-8af3-5b7178d10533",
      "machine_code": "ASM-02",
      "machine_name": "ASM Machine 02 [PLANT TO CONFIRM NAME]",
      "area_id": "ee20d641-e13e-48db-9682-a259132ccf43",
      "area_code": "ASSEMBLY_ONLINE",
      "period_type": "WEEKLY",
      "period_start": "2026-12-19T00:00:00Z",
      "period_end": "2026-12-26T16:51:19.364596Z",
      "score": null,
      "category": "INSUFFICIENT_DATA",
      "data_sufficiency": "INSUFFICIENT",
      "inspection_count": 0,
      "components": {},
      "explanation": [
        "Only 0 submitted inspection(s) in period; minimum 5 required — machine is NOT classified healthy on insufficient data."
      ],
      "config_version": 1,
      "computed_at": "2026-12-26T16:51:19.364596Z",
      "disclaimer": "Quality-health indicator based on available inspection records. Proposed bands/weights, not official company quality standards and not a certified predictive-maintenance result."
    },
    {
      "id": "db0c1e56-db99-4364-bd11-0935e8fafdda",
      "machine_id": "328d648d-268e-4bd4-8ddb-af7c2f089f1d",
      "machine_code": "ASM-03",
      "machine_name": "ASM Machine 03 [PLANT TO CONFIRM NAME]",
      "area_id": "ee20d641-e13e-48db-9682-a259132ccf43",
      "area_code": "ASSEMBLY_ONLINE",
      "period_type": "WEEKLY",
      "period_start": "2026-12-19T00:00:00Z",
      "period_end": "2026-12-26T16:51:19.446155Z",
      "score": null,
      "category": "INSUFFICIENT_DATA",
      "data_sufficiency": "INSUFFICIENT",
      "inspection_count": 0,
      "components": {},
      "explanation": [
        "Only 0 submitted inspection(s) in period; minimum 5 required — machine is NOT classified healthy on insufficient data."
      ],
      "config_version": 1,
      "computed_at": "2026-12-26T16:51:19.446155Z",
      "disclaimer": "Quality-health indicator based on available inspection records. Proposed bands/weights, not official company quality standards and not a certified predictive-maintenance result."
    },
    {
      "id": "89e6c9d5-d8d4-46be-8222-abbdcff300e4",
      "machine_id": "7eaaa802-73fe-4cf1-b5ee-7819f593e306",
      "machine_code": "ASM-04",
      "machine_name": "ASM Machine 04 [PLANT TO CONFIRM NAME]",
      "area_id": "ee20d641-e13e-48db-9682-a259132ccf43",
      "area_code": "ASSEMBLY_ONLINE",
      "period_type": "WEEKLY",
      "period_start": "2026-12-19T00:00:00Z",
      "period_end": "2026-12-26T16:51:19.455973Z",
      "score": null,
      "category": "INSUFFICIENT_DATA",
      "data_sufficiency": "INSUFFICIENT",
      "inspection_count": 0,
      "components": {},
      "explanation": [
        "Only 0 submitted inspection(s) in period; minimum 5 required — machine is NOT classified healthy on insufficient data."
      ],
      "config_version": 1,
      "computed_at": "2026-12-26T16:51:19.455973Z",
      "disclaimer": "Quality-health indicator based on available inspection records. Proposed bands/weights, not official company quality standards and not a certified predictive-maintenance result."
    },
    "... truncated: 36 more items (total 41)"
  ]
}
```

### GET /api/v1/intelligence/machine-health/areas/comparison
- Called: `GET /api/v1/intelligence/machine-health/areas/comparison?period_type=WEEKLY` · Role: Quality Manager · Status: **200** · 4010.9 ms

Request:
```json
(no body)
```

Real response:
```json
{
  "period_type": "WEEKLY",
  "disclaimer": "Quality-health indicator based on available inspection records. Proposed bands/weights, not official company quality standards and not a certified predictive-maintenance result.",
  "areas": [
    {
      "area_code": "ASSEMBLY_ONLINE",
      "area_name": "Assembly – Online Inspection",
      "machines": 7,
      "scored": 0,
      "insufficient_data": 7,
      "_score_sum": 0.0,
      "categories": {
        "INSUFFICIENT_DATA": 7
      },
      "average_score": null
    },
    {
      "area_code": "FIREWALL",
      "area_name": "Firewall Inspection",
      "machines": 5,
      "scored": 0,
      "insufficient_data": 5,
      "_score_sum": 0.0,
      "categories": {
        "INSUFFICIENT_DATA": 5
      },
      "average_score": null
    },
    {
      "area_code": "MOULDING",
      "area_name": "Moulding",
      "machines": 29,
      "scored": 1,
      "insufficient_data": 28,
      "categories": {
        "NEEDS_ATTENTION": 1,
        "INSUFFICIENT_DATA": 28
      },
      "average_score": 65.2
    }
  ]
}
```

### GET /api/v1/intelligence/machine-health/{machine_id}
- Called: `GET /api/v1/intelligence/machine-health/186cedb8-8b43-43a7-8ae7-ae218a171eed?period_type=WEEKLY` · Role: Quality Manager · Status: **200** · 93.1 ms

Request:
```json
(no body)
```

Real response:
```json
{
  "id": "c408d715-5586-4f19-8303-c68cf7a94c6a",
  "machine_id": "186cedb8-8b43-43a7-8ae7-ae218a171eed",
  "machine_code": "MLD-01",
  "machine_name": "MLD Machine 01 [PLANT TO CONFIRM NAME]",
  "area_id": "f50102f1-6045-49d7-b44e-cb8cbb6b59f7",
  "area_code": "MOULDING",
  "period_type": "WEEKLY",
  "period_start": "2026-12-19T00:00:00Z",
  "period_end": "2026-12-26T16:51:25.773026Z",
  "score": 65.2,
  "category": "NEEDS_ATTENTION",
  "data_sufficiency": "SUFFICIENT",
  "inspection_count": 5,
  "components": {
    "rejection_rate": {
      "weight": 0.4,
      "score": 100.0,
      "rejected": 0,
      "total": 5,
      "rate": 0.0
    },
    "repeat_defect_frequency": {
      "weight": 0.3,
      "score": 0.0,
      "repeat_events": 3,
      "ng_total": 4
    },
    "ng_checkpoint_severity": {
      "weight": 0.2,
      "score": 76.0,
      "distinct_ng_checkpoints": 1,
      "worst_checkpoint_ng_count": 4
    },
    "unresolved_alerts": {
      "weight": 0.1,
      "score": 100.0,
      "open_alerts": 0
    }
  },
  "explanation": [
    "Repeated NG at Checkpoint CP-01 (4 times in period)"
  ],
  "config_version": 1,
  "computed_at": "2026-12-26T16:51:25.773026Z",
  "disclaimer": "Quality-health indicator based on available inspection records. Proposed bands/weights, not official company quality standards and not a certified predictive-maintenance result."
}
```

### GET /api/v1/intelligence/machine-health/{machine_id}/history
- Called: `GET /api/v1/intelligence/machine-health/186cedb8-8b43-43a7-8ae7-ae218a171eed/history` · Role: Quality Manager · Status: **200** · 109.4 ms

Request:
```json
(no body)
```

Real response:
```json
[
  {
    "id": "10bacab2-160d-4021-91dd-c77d87e2cea8",
    "period_type": "WEEKLY",
    "period_start": "2026-12-19T00:00:00",
    "score": 65.2,
    "category": "NEEDS_ATTENTION",
    "components": {
      "rejection_rate": {
        "weight": 0.4,
        "score": 100.0,
        "rejected": 0,
        "total": 5,
        "rate": 0.0
      },
      "repeat_defect_frequency": {
        "weight": 0.3,
        "score": 0.0,
        "repeat_events": 3,
        "ng_total": 4
      },
      "ng_checkpoint_severity": {
        "weight": 0.2,
        "score": 76.0,
        "distinct_ng_checkpoints": 1,
        "worst_checkpoint_ng_count": 4
      },
      "unresolved_alerts": {
        "weight": 0.1,
        "score": 100.0,
        "open_alerts": 0
      }
    },
    "config_version": 1,
    "recorded_at": "2026-12-26T16:51:25.773026"
  },
  {
    "id": "67b10f44-ad88-42cc-882b-64e50a5325e4",
    "period_type": "WEEKLY",
    "period_start": "2026-12-19T00:00:00",
    "score": 65.2,
    "category": "NEEDS_ATTENTION",
    "components": {
      "rejection_rate": {
        "weight": 0.4,
        "score": 100.0,
        "rejected": 0,
        "total": 5,
        "rate": 0.0
      },
      "repeat_defect_frequency": {
        "weight": 0.3,
        "score": 0.0,
        "repeat_events": 3,
        "ng_total": 4
      },
      "ng_checkpoint_severity": {
        "weight": 0.2,
        "score": 76.0,
        "distinct_ng_checkpoints": 1,
        "worst_checkpoint_ng_count": 4
      },
      "unresolved_alerts": {
        "weight": 0.1,
        "score": 100.0,
        "open_alerts": 0
      }
    },
    "config_version": 1,
    "recorded_at": "2026-12-26T16:51:22.770968"
  },
  {
    "id": "a2f7e4f2-9b34-48f0-9321-68cf6fd1262b",
    "period_type": "WEEKLY",
    "period_start": "2026-12-19T00:00:00",
    "score": 65.2,
    "category": "NEEDS_ATTENTION",
    "components": {
      "rejection_rate": {
        "weight": 0.4,
        "score": 100.0,
        "rejected": 0,
        "total": 5,
        "rate": 0.0
      },
      "repeat_defect_frequency": {
        "weight": 0.3,
        "score": 0.0,
        "repeat_events": 3,
        "ng_total": 4
      },
      "ng_checkpoint_severity": {
        "weight": 0.2,
        "score": 76.0,
        "distinct_ng_checkpoints": 1,
        "worst_checkpoint_ng_count": 4
      },
      "unresolved_alerts": {
        "weight": 0.1,
        "score": 100.0,
        "open_alerts": 0
      }
    },
    "config_version": 1,
    "recorded_at": "2026-12-26T16:51:19.862084"
  }
]
```

### GET /api/v1/intelligence/health-config
- Called: `GET /api/v1/intelligence/health-config` · Role: Quality Manager · Status: **200** · 197.9 ms

Request:
```json
(no body)
```

Real response:
```json
{
  "version": 1,
  "is_demo": true,
  "weights": {
    "rejection_rate": 0.4,
    "repeat_defect_frequency": 0.3,
    "ng_checkpoint_severity": 0.2,
    "unresolved_alerts": 0.1
  },
  "bands": [
    {
      "min": 90,
      "max": 100,
      "category": "EXCELLENT"
    },
    {
      "min": 75,
      "max": 89.999,
      "category": "GOOD"
    },
    {
      "min": 60,
      "max": 74.999,
      "category": "NEEDS_ATTENTION"
    },
    {
      "min": 40,
      "max": 59.999,
      "category": "POOR"
    },
    {
      "min": 0,
      "max": 39.999,
      "category": "CRITICAL"
    }
  ],
  "min_inspections": 5,
  "note": "DEMO proposed model — Quality-health indicator based on available inspection records. Proposed bands/weights, not official company quality standards and not a certified predictive-maintenance result.",
  "disclaimer": "Quality-health indicator based on available inspection records. Proposed bands/weights, not official company quality standards and not a certified predictive-maintenance result."
}
```

### PUT /api/v1/intelligence/health-config
- Called: `PUT /api/v1/intelligence/health-config` · Role: Quality Manager · Status: **200** · 219.6 ms

Request:
```json
{
  "weights": {
    "rejection_rate": 0.4,
    "repeat_defect_frequency": 0.3,
    "ng_checkpoint_severity": 0.2,
    "unresolved_alerts": 0.1
  },
  "bands": [
    {
      "min": 90,
      "max": 100,
      "category": "EXCELLENT"
    },
    {
      "min": 75,
      "max": 89.999,
      "category": "GOOD"
    },
    {
      "min": 60,
      "max": 74.999,
      "category": "NEEDS_ATTENTION"
    },
    {
      "min": 40,
      "max": 59.999,
      "category": "POOR"
    },
    {
      "min": 0,
      "max": 39.999,
      "category": "CRITICAL"
    }
  ],
  "min_inspections": 5,
  "note": "API capture - values unchanged"
}
```

Real response:
```json
{
  "version": 2,
  "is_demo": false,
  "weights": {
    "rejection_rate": 0.4,
    "repeat_defect_frequency": 0.3,
    "ng_checkpoint_severity": 0.2,
    "unresolved_alerts": 0.1
  },
  "bands": [
    {
      "min": 90,
      "max": 100,
      "category": "EXCELLENT"
    },
    {
      "min": 75,
      "max": 89.999,
      "category": "GOOD"
    },
    {
      "min": 60,
      "max": 74.999,
      "category": "NEEDS_ATTENTION"
    },
    {
      "min": 40,
      "max": 59.999,
      "category": "POOR"
    },
    {
      "min": 0,
      "max": 39.999,
      "category": "CRITICAL"
    }
  ],
  "min_inspections": 5,
  "note": "API capture - values unchanged",
  "disclaimer": "Quality-health indicator based on available inspection records. Proposed bands/weights, not official company quality standards and not a certified predictive-maintenance result."
}
```

### GET /api/v1/intelligence/shifts
- Called: `GET /api/v1/intelligence/shifts` · Role: Quality Manager · Status: **200** · 206.0 ms

Request:
```json
(no body)
```

Real response:
```json
[
  {
    "id": "e094c35f-5da1-4e08-8846-b861d64f5d31",
    "area_id": "7d6e413b-fc4f-4bfb-8071-319f3256a04f",
    "area_code": "FIREWALL",
    "area_name": "Firewall Inspection",
    "name": "Shift A (DEMO)",
    "start_time": "06:00",
    "end_time": "14:00",
    "timezone": "Asia/Kolkata",
    "is_active": true,
    "is_demo": true
  },
  {
    "id": "0c6e7afc-a03b-440d-8e19-675d7e9cf38b",
    "area_id": "7d6e413b-fc4f-4bfb-8071-319f3256a04f",
    "area_code": "FIREWALL",
    "area_name": "Firewall Inspection",
    "name": "Shift B (DEMO)",
    "start_time": "14:00",
    "end_time": "22:00",
    "timezone": "Asia/Kolkata",
    "is_active": true,
    "is_demo": true
  },
  {
    "id": "103e78af-5582-49d5-a92d-239452958a14",
    "area_id": "7d6e413b-fc4f-4bfb-8071-319f3256a04f",
    "area_code": "FIREWALL",
    "area_name": "Firewall Inspection",
    "name": "Shift C (DEMO)",
    "start_time": "22:00",
    "end_time": "06:00",
    "timezone": "Asia/Kolkata",
    "is_active": true,
    "is_demo": true
  },
  {
    "id": "3b429d5f-a19f-4d61-918d-a6af8434885f",
    "area_id": "ee20d641-e13e-48db-9682-a259132ccf43",
    "area_code": "ASSEMBLY_ONLINE",
    "area_name": "Assembly – Online Inspection",
    "name": "Shift A (DEMO)",
    "start_time": "06:00",
    "end_time": "14:00",
    "timezone": "Asia/Kolkata",
    "is_active": true,
    "is_demo": true
  },
  {
    "id": "5f11ff87-d078-4510-a850-ffd9332d91e8",
    "area_id": "ee20d641-e13e-48db-9682-a259132ccf43",
    "area_code": "ASSEMBLY_ONLINE",
    "area_name": "Assembly – Online Inspection",
    "name": "Shift B (DEMO)",
    "start_time": "14:00",
    "end_time": "22:00",
    "timezone": "Asia/Kolkata",
    "is_active": true,
    "is_demo": true
  },
  "... truncated: 4 more items (total 9)"
]
```

### POST /api/v1/intelligence/shifts
- Called: `POST /api/v1/intelligence/shifts` · Role: Administrator · Status: **201** · 76.6 ms

Request:
```json
{
  "area_id": "f50102f1-6045-49d7-b44e-cb8cbb6b59f7",
  "name": "DEMO Capture Shift 24ddcc",
  "start_time": "06:00",
  "end_time": "14:00",
  "timezone": "Asia/Kolkata"
}
```

Real response:
```json
{
  "id": "8c46af71-8bf6-42a4-85bf-9efd81451d27",
  "area_id": "f50102f1-6045-49d7-b44e-cb8cbb6b59f7",
  "area_code": "MOULDING",
  "area_name": "Moulding",
  "name": "DEMO Capture Shift 24ddcc",
  "start_time": "06:00",
  "end_time": "14:00",
  "timezone": "Asia/Kolkata",
  "is_active": true,
  "is_demo": false
}
```

### PATCH /api/v1/intelligence/shifts/{shift_id}
- Called: `PATCH /api/v1/intelligence/shifts/8c46af71-8bf6-42a4-85bf-9efd81451d27` · Role: Administrator · Status: **200** · 302.3 ms

Request:
```json
{
  "name": "DEMO Capture Shift 24ddcc (Updated)"
}
```

Real response:
```json
{
  "id": "8c46af71-8bf6-42a4-85bf-9efd81451d27",
  "area_id": "f50102f1-6045-49d7-b44e-cb8cbb6b59f7",
  "area_code": "MOULDING",
  "area_name": "Moulding",
  "name": "DEMO Capture Shift 24ddcc (Updated)",
  "start_time": "06:00",
  "end_time": "14:00",
  "timezone": "Asia/Kolkata",
  "is_active": true,
  "is_demo": false
}
```

### GET /api/v1/intelligence/handovers
- Called: `GET /api/v1/intelligence/handovers` · Role: Quality Manager · Status: **200** · 289.9 ms

Request:
```json
(no body)
```

Real response:
```json
[]
```

### POST /api/v1/intelligence/handovers/generate
- Called: `POST /api/v1/intelligence/handovers/generate` · Role: Quality Engineer · Status: **200** · 1608.6 ms

Request:
```json
{
  "shift_id": "8c46af71-8bf6-42a4-85bf-9efd81451d27"
}
```

Real response:
```json
{
  "id": "5e1b5ad7-7d7a-4cff-b4e6-a4a77904203f",
  "shift_id": "8c46af71-8bf6-42a4-85bf-9efd81451d27",
  "shift_name": "DEMO Capture Shift 24ddcc (Updated)",
  "shift_is_demo": false,
  "area_id": "f50102f1-6045-49d7-b44e-cb8cbb6b59f7",
  "area_code": "MOULDING",
  "area_name": "Moulding",
  "period_start": "2026-12-26T00:30:00Z",
  "period_end": "2026-12-26T08:30:00Z",
  "status": "GENERATED",
  "summary": {
    "total_inspections": 0,
    "approved": 0,
    "rejected": 0,
    "pending": 0,
    "under_review": 0,
    "by_status": {},
    "ng_checkpoint_summary": [],
    "repeat_defect_alerts_open": 0,
    "machines_requiring_attention": [],
    "unresolved_quality_issues": 0,
    "pending_quality_reviews": 4,
    "open_escalations": 0
  },
  "generated_by": "5d617e18-8c76-4ee3-94b5-137b366b1695",
  "generation": "MANUAL",
  "generated_at": "2026-12-26T16:51:28.566333Z",
  "acknowledgements": [],
  "items": [
    {
      "id": "e84b7160-a73d-4ffc-8d9a-3ef53bce90e6",
      "item_type": "PENDING_REVIEW",
      "entity_type": "inspection",
      "entity_id": "d37d6f58-d028-4c00-92b3-9938c9259081",
      "title": "Inspection FPA-2026-000002 UNDER_REVIEW awaiting Quality review",
      "details": {
        "status": "UNDER_REVIEW",
        "machine_code": "MLD-01"
      },
      "status": "OPEN"
    },
    {
      "id": "57a4f50f-92e8-43ec-a3fb-fa890137e5a2",
      "item_type": "PENDING_REVIEW",
      "entity_type": "inspection",
      "entity_id": "af44d3b2-fdf7-474a-8fe3-9280219de3ba",
      "title": "Inspection FPA-2026-000003 UNDER_REVIEW awaiting Quality review",
      "details": {
        "status": "UNDER_REVIEW",
        "machine_code": "MLD-01"
      },
      "status": "OPEN"
    },
    {
      "id": "36472679-a88d-4395-af07-704d2174daf5",
      "item_type": "PENDING_REVIEW",
      "entity_type": "inspection",
      "entity_id": "b4003ee7-0378-4d0c-a59e-25298d5415df",
      "title": "Inspection FPA-2026-000004 UNDER_REVIEW awaiting Quality review",
      "details": {
        "status": "UNDER_REVIEW",
        "machine_code": "MLD-01"
      },
      "status": "OPEN"
    },
    {
      "id": "9191dc23-8719-4fc0-840d-80245da74c86",
      "item_type": "PENDING_REVIEW",
      "entity_type": "inspection",
      "entity_id": "8ab22010-d7a8-4ec4-a2bc-9c43de95b29b",
      "title": "Inspection FPA-2026-000005 UNDER_REVIEW awaiting Quality review",
      "details": {
        "status": "UNDER_REVIEW",
        "machine_code": "MLD-01"
      },
      "status": "OPEN"
    }
  ],
  "created": true
}
```

### POST /api/v1/intelligence/handovers/generate-due
- Called: `POST /api/v1/intelligence/handovers/generate-due` · Role: Quality Engineer · Status: **200** · 6689.8 ms

Request:
```json
{}
```

Real response:
```json
{
  "generated": [
    {
      "shift_id": "70b594a2-4c03-4d2d-a8d5-7e4b2726f1a8",
      "shift_name": "Shift A (DEMO)",
      "handover_id": "53d4d058-3193-4dd4-9a75-d2ab932f1901",
      "created": true
    },
    {
      "shift_id": "22dbfce6-6b53-45a9-9e9b-c184bb2cafdf",
      "shift_name": "Shift B (DEMO)",
      "handover_id": "8d16cf6d-22e7-4797-8312-265de6cb357a",
      "created": true
    },
    {
      "shift_id": "2ce91ee6-9f3a-4ff5-8578-0f73bf9e579f",
      "shift_name": "Shift C (DEMO)",
      "handover_id": "128f59c4-8eac-48a4-a62e-26e5337b98f0",
      "created": true
    },
    {
      "shift_id": "3b429d5f-a19f-4d61-918d-a6af8434885f",
      "shift_name": "Shift A (DEMO)",
      "handover_id": "d6e05986-b60c-49d5-96cc-eaa2acd49e9c",
      "created": true
    },
    {
      "shift_id": "5f11ff87-d078-4510-a850-ffd9332d91e8",
      "shift_name": "Shift B (DEMO)",
      "handover_id": "29eebc5d-ace3-417a-b7ba-20ddd1cd5f2e",
      "created": true
    },
    "... truncated: 5 more items (total 10)"
  ]
}
```

### GET /api/v1/intelligence/handovers/{handover_id}
- Called: `GET /api/v1/intelligence/handovers/5e1b5ad7-7d7a-4cff-b4e6-a4a77904203f` · Role: Quality Manager · Status: **200** · 99.2 ms

Request:
```json
(no body)
```

Real response:
```json
{
  "id": "5e1b5ad7-7d7a-4cff-b4e6-a4a77904203f",
  "shift_id": "8c46af71-8bf6-42a4-85bf-9efd81451d27",
  "shift_name": "DEMO Capture Shift 24ddcc (Updated)",
  "shift_is_demo": false,
  "area_id": "f50102f1-6045-49d7-b44e-cb8cbb6b59f7",
  "area_code": "MOULDING",
  "area_name": "Moulding",
  "period_start": "2026-12-26T00:30:00Z",
  "period_end": "2026-12-26T08:30:00Z",
  "status": "GENERATED",
  "summary": {
    "total_inspections": 0,
    "approved": 0,
    "rejected": 0,
    "pending": 0,
    "under_review": 0,
    "by_status": {},
    "ng_checkpoint_summary": [],
    "repeat_defect_alerts_open": 0,
    "machines_requiring_attention": [],
    "unresolved_quality_issues": 0,
    "pending_quality_reviews": 4,
    "open_escalations": 0
  },
  "generated_by": "5d617e18-8c76-4ee3-94b5-137b366b1695",
  "generation": "MANUAL",
  "generated_at": "2026-12-26T16:51:28.566333Z",
  "acknowledgements": [],
  "items": [
    {
      "id": "e84b7160-a73d-4ffc-8d9a-3ef53bce90e6",
      "item_type": "PENDING_REVIEW",
      "entity_type": "inspection",
      "entity_id": "d37d6f58-d028-4c00-92b3-9938c9259081",
      "title": "Inspection FPA-2026-000002 UNDER_REVIEW awaiting Quality review",
      "details": {
        "status": "UNDER_REVIEW",
        "machine_code": "MLD-01"
      },
      "status": "OPEN"
    },
    {
      "id": "57a4f50f-92e8-43ec-a3fb-fa890137e5a2",
      "item_type": "PENDING_REVIEW",
      "entity_type": "inspection",
      "entity_id": "af44d3b2-fdf7-474a-8fe3-9280219de3ba",
      "title": "Inspection FPA-2026-000003 UNDER_REVIEW awaiting Quality review",
      "details": {
        "status": "UNDER_REVIEW",
        "machine_code": "MLD-01"
      },
      "status": "OPEN"
    },
    {
      "id": "36472679-a88d-4395-af07-704d2174daf5",
      "item_type": "PENDING_REVIEW",
      "entity_type": "inspection",
      "entity_id": "b4003ee7-0378-4d0c-a59e-25298d5415df",
      "title": "Inspection FPA-2026-000004 UNDER_REVIEW awaiting Quality review",
      "details": {
        "status": "UNDER_REVIEW",
        "machine_code": "MLD-01"
      },
      "status": "OPEN"
    },
    {
      "id": "9191dc23-8719-4fc0-840d-80245da74c86",
      "item_type": "PENDING_REVIEW",
      "entity_type": "inspection",
      "entity_id": "8ab22010-d7a8-4ec4-a2bc-9c43de95b29b",
      "title": "Inspection FPA-2026-000005 UNDER_REVIEW awaiting Quality review",
      "details": {
        "status": "UNDER_REVIEW",
        "machine_code": "MLD-01"
      },
      "status": "OPEN"
    }
  ]
}
```

### POST /api/v1/intelligence/handovers/{handover_id}/acknowledge
- Called: `POST /api/v1/intelligence/handovers/5e1b5ad7-7d7a-4cff-b4e6-a4a77904203f/acknowledge` · Role: Quality Engineer · Status: **200** · 299.2 ms

Request:
```json
{
  "ack_role": "OUTGOING",
  "remarks": "Outgoing acknowledgement - API capture demo"
}
```

Real response:
```json
{
  "id": "5e1b5ad7-7d7a-4cff-b4e6-a4a77904203f",
  "shift_id": "8c46af71-8bf6-42a4-85bf-9efd81451d27",
  "shift_name": "DEMO Capture Shift 24ddcc (Updated)",
  "shift_is_demo": false,
  "area_id": "f50102f1-6045-49d7-b44e-cb8cbb6b59f7",
  "area_code": "MOULDING",
  "area_name": "Moulding",
  "period_start": "2026-12-26T00:30:00Z",
  "period_end": "2026-12-26T08:30:00Z",
  "status": "OUTGOING_REVIEWED",
  "summary": {
    "total_inspections": 0,
    "approved": 0,
    "rejected": 0,
    "pending": 0,
    "under_review": 0,
    "by_status": {},
    "ng_checkpoint_summary": [],
    "repeat_defect_alerts_open": 0,
    "machines_requiring_attention": [],
    "unresolved_quality_issues": 0,
    "pending_quality_reviews": 4,
    "open_escalations": 0
  },
  "generated_by": "5d617e18-8c76-4ee3-94b5-137b366b1695",
  "generation": "MANUAL",
  "generated_at": "2026-12-26T16:51:28.566333Z",
  "acknowledgements": [
    {
      "id": "d922d164-75dc-4d8e-9551-fed791516deb",
      "user_id": "5d617e18-8c76-4ee3-94b5-137b366b1695",
      "user_name": "Demo Quality Engineer",
      "ack_role": "OUTGOING",
      "remarks": "Outgoing acknowledgement - API capture demo",
      "acknowledged_at": "2026-12-26T16:51:35.840787Z"
    }
  ],
  "items": [
    {
      "id": "e84b7160-a73d-4ffc-8d9a-3ef53bce90e6",
      "item_type": "PENDING_REVIEW",
      "entity_type": "inspection",
      "entity_id": "d37d6f58-d028-4c00-92b3-9938c9259081",
      "title": "Inspection FPA-2026-000002 UNDER_REVIEW awaiting Quality review",
      "details": {
        "status": "UNDER_REVIEW",
        "machine_code": "MLD-01"
      },
      "status": "OPEN"
    },
    {
      "id": "57a4f50f-92e8-43ec-a3fb-fa890137e5a2",
      "item_type": "PENDING_REVIEW",
      "entity_type": "inspection",
      "entity_id": "af44d3b2-fdf7-474a-8fe3-9280219de3ba",
      "title": "Inspection FPA-2026-000003 UNDER_REVIEW awaiting Quality review",
      "details": {
        "status": "UNDER_REVIEW",
        "machine_code": "MLD-01"
      },
      "status": "OPEN"
    },
    {
      "id": "36472679-a88d-4395-af07-704d2174daf5",
      "item_type": "PENDING_REVIEW",
      "entity_type": "inspection",
      "entity_id": "b4003ee7-0378-4d0c-a59e-25298d5415df",
      "title": "Inspection FPA-2026-000004 UNDER_REVIEW awaiting Quality review",
      "details": {
        "status": "UNDER_REVIEW",
        "machine_code": "MLD-01"
      },
      "status": "OPEN"
    },
    {
      "id": "9191dc23-8719-4fc0-840d-80245da74c86",
      "item_type": "PENDING_REVIEW",
      "entity_type": "inspection",
      "entity_id": "8ab22010-d7a8-4ec4-a2bc-9c43de95b29b",
      "title": "Inspection FPA-2026-000005 UNDER_REVIEW awaiting Quality review",
      "details": {
        "status": "UNDER_REVIEW",
        "machine_code": "MLD-01"
      },
      "status": "OPEN"
    }
  ]
}
```

### GET /api/v1/intelligence/handovers/{handover_id}/pdf
- Called: `GET /api/v1/intelligence/handovers/5e1b5ad7-7d7a-4cff-b4e6-a4a77904203f/pdf` · Role: Quality Manager · Status: **200** · 196.7 ms

Request:
```json
(no body)
```

Real response:
```json
{
  "_binary_response": true,
  "content_type": "application/pdf",
  "size_bytes": 2309,
  "sha256": "aab6fe18ccde803ae4ff263840f47a575e7ca79346076bbbf3b1bd50056b4350",
  "first_bytes_hex": "255044462d312e330a25938c8b9e2052"
}
```
