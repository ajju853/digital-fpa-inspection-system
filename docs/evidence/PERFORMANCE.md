# Performance evidence (Phase 11, local)

Method: FastAPI TestClient, SQLite, 5,000 seeded inspections, 10 runs/endpoint,
2026-12-26. Postgres numbers pending Docker availability (Partial).

| Endpoint | p50 | p95 | max |
|---|---:|---:|---:|
| GET /dashboard/summary | 43.3ms | 48.4ms | 75.7ms |
| GET /inspections?limit=25 | 26.5ms | 33.6ms | 52.5ms |
| GET /reviews/queue | 11.4ms | 30.6ms | 96.6ms |
| GET /machines?page_size=50 | 24.1ms | 25.5ms | 34.0ms |
| GET /sync/reference-data | 32.1ms | 33.6ms | 48.2ms |

Design: composite indexes per LLD §10 query catalogue, cursor pagination,
eager loading (joinedload) on list/detail paths, aggregation in SQL.
Budget (docs/API-CONTRACT-AND-PERFORMANCE.md): p95 < 300ms list/dashboard — met locally.
