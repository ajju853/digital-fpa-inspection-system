# API Negative Responses — real captured examples

Generated from the FastAPI test client against a seeded DEMO database
(review finding: the 109-API capture contained only 2xx responses).
UUIDs redacted; no tokens/passwords. Error envelope:
`{"error": {"code", "message", "details"}, "request_id"}`.

## Auth & Users

### no token — `GET /auth/me` → 401

```json
{"error":{"code":"UNAUTHENTICATED","message":"Authentication required","details":{},"request_id":"<uuid>"}}
```

### bad credentials — `POST /auth/login` → 401

```json
{"error":{"code":"UNAUTHENTICATED","message":"Invalid username or password","details":{},"request_id":"<uuid>"}}
```

### inspector lists users (403) — `GET /users` → 403

```json
{"error":{"code":"FORBIDDEN","message":"Missing permission: users:read","details":{},"request_id":"<uuid>"}}
```

### unknown user (404) — `GET /users/{id}` → 404

```json
{"error":{"code":"NOT_FOUND","message":"User not found","details":{},"request_id":"<uuid>"}}
```

### invalid user payload (422) — `POST /users` → 422

```json
{"error":{"code":"VALIDATION_ERROR","message":"Validation failed","details":{"fields":{"username":["String should have at least 3 characters"],"full_name":["Field required"],"password":["Field required"]}},"request_id":"<uuid>"}}
```

## Master Data

### unknown machine (404) — `GET /machines/{id}` → 404

```json
{"error":{"code":"NOT_FOUND","message":"Machine not found","details":{},"request_id":"<uuid>"}}
```

### inspector creates machine (403) — `POST /machines` → 403

```json
{"error":{"code":"FORBIDDEN","message":"Missing permission: machines:manage","details":{},"request_id":"<uuid>"}}
```

### duplicate machine code (422) — `POST /machines` → 422

```json
{"error":{"code":"VALIDATION_ERROR","message":"Machine code already exists","details":{"fields":{"code":["duplicate"]}},"request_id":"<uuid>"}}
```

### malformed QR payload (422) — `POST /machines/qr/validate` → 422

```json
{"error":{"code":"VALIDATION_ERROR","message":"Malformed QR payload","details":{"fields":{"qr_payload":["invalid format or checksum"]}},"request_id":"<uuid>"}}
```

## Templates

### unknown template version (404) — `GET /template-versions/{id}` → 404

```json
{"error":{"code":"NOT_FOUND","message":"Template version not found","details":{},"request_id":"<uuid>"}}
```

### edit published version (409) — `PATCH /template-versions/{id}` → 409

```json
{"error":{"code":"INVALID_STATE_TRANSITION","message":"Only DRAFT template versions can be edited; create a new version","details":{},"request_id":"<uuid>"}}
```

## Inspections

### submit incomplete (422) — `POST /inspections/{id}/submit` → 422

```json
{"error":{"code":"INCOMPLETE_INSPECTION","message":"Inspection is incomplete; complete missing items before submit","details":{"missing":["checkpoint:CP-01","checkpoint:CP-02","checkpoint:CP-03","checkpoint:CP-04","checkpoint:CP-05","checkpoint:CP-06","checkpoint:CP-07","checkpoint:CP-08","checkpoint:CP-09","checkpoint:CP-10","checkpoint:CP-11","checkpoint:CP-12","checkpoint:CP-13","checkpoint:CP-14","checkpoint:CP-15","checkpoint:CP-16","checkpoint:CP-17","checkpoint:CP-18","checkpoint:CP-19","checkpoint:CP-20","barcode:INTERNAL","barcode:EXTERNAL","barcode:BIN_CARD","surface_grade","barcode_
```

### unknown inspection (404) — `GET /inspections/{id}` → 404

```json
{"error":{"code":"NOT_FOUND","message":"Inspection not found","details":{},"request_id":"<uuid>"}}
```

### inspector review queue (403) — `GET /reviews/queue` → 403

```json
{"error":{"code":"FORBIDDEN","message":"Missing permission: inspections:review","details":{},"request_id":"<uuid>"}}
```

### invalid status filter (422) — `GET /inspections?status=BOGUS` → 422

```json
{"error":{"code":"VALIDATION_ERROR","message":"Unknown status: ['BOGUS']","details":{"fields":{"status":["unknown value"]}},"request_id":"<uuid>"}}
```

### barcode lookup unknown (404/422) — `POST /inspections/barcode-lookup` → 403

```json
{"error":{"code":"FORBIDDEN","message":"Missing permission: inspections:review","details":{},"request_id":"<uuid>"}}
```

## Photos

### unknown photo (404) — `GET /photos/{id}/content` → 404

```json
{"error":{"code":"NOT_FOUND","message":"Photo not available","details":{},"request_id":"<uuid>"}}
```

## Reports

### unknown export (404) — `GET /reports/exports/{id}` → 404

```json
{"error":{"code":"NOT_FOUND","message":"Report export not found","details":{},"request_id":"<uuid>"}}
```

## Platform

### inspector audit logs (403) — `GET /audit-logs` → 403

```json
{"error":{"code":"FORBIDDEN","message":"Missing permission: audit:read","details":{},"request_id":"<uuid>"}}
```

## Quality Intelligence

### unknown alert (404) — `GET /intelligence/alerts/{id}` → 404

```json
{"error":{"code":"NOT_FOUND","message":"Repeat-defect alert not found","details":{},"request_id":"<uuid>"}}
```

### inspector alert config write (403) — `PUT /intelligence/alert-config` → 403

```json
{"error":{"code":"FORBIDDEN","message":"Missing permission: intelligence:configure","details":{},"request_id":"<uuid>"}}
```

### unknown handover ack (404) — `POST /intelligence/handovers/{id}/acknowledge` → 404

```json
{"error":{"code":"NOT_FOUND","message":"Shift handover not found","details":{},"request_id":"<uuid>"}}
```
