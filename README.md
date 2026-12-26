# Digital FPA Inspection Management System

Enterprise First Piece Approval (FPA) inspection platform for manufacturing:
41 machines/stations (Moulding 29, Assembly Online 7, Firewall 5), 20
configurable checkpoints, internal/external/bin-card barcode traceability,
Grade A/B/C surface references, photographic evidence, backend-calculated
status, Quality Engineer review, dashboards, Excel/PDF reports, audit trail,
offline mobile drafts with sync.

## Stack
- Mobile: React Native + Expo + TypeScript (`mobile/`)
- Web: React + TypeScript + Vite (`web/`)
- Backend: Python FastAPI + SQLAlchemy + Alembic (`backend/`)
- Database: PostgreSQL 16 (SQLite for local tests)
- Infra: Docker Compose, GitHub Actions CI

## Quick start (local dev)
```bash
# Backend
cd backend && python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
PYTHONPATH=. .venv/bin/alembic upgrade head   # PYTHONPATH=. required (alembic/env.py imports app.*); schema is Alembic-only, API refuses to boot on an unmigrated/behind DB
SEED_DEMO_USERS=1 .venv/bin/uvicorn app.main:app --port 8000
# (throwaway local DB only: AUTO_CREATE_SCHEMA=1 skips Alembic; forbidden when APP_ENV=production,
#  which also requires a strong JWT_SECRET >= 32 chars or startup fails)
# demo users: admin / inspector01 / qe01 / qm01  (password ChangeMe@123, change on first login)

# Tests
.venv/bin/python -m pytest tests/ -q

# Web
cd ../web && npm install && npm run dev

# Mobile
cd ../mobile && npm install && npx expo start
```

## Docker
```bash
cp .env.example .env   # set strong POSTGRES_PASSWORD and JWT_SECRET
docker compose up --build
```

## Docs
- [PRD](docs/PRD.md) · [HLD](docs/HLD.md) · [LLD](docs/LLD.md)
- [UI Role Matrix](docs/UI-ROLE-MATRIX.md) · [Research & ADR](docs/RESEARCH-AND-ADR.md)
- [API Contract & Performance](docs/API-CONTRACT-AND-PERFORMANCE.md)
- [Security Audit](docs/SECURITY-AUDIT.md) · [Checkpoint](docs/CHECKPOINT.md)

Quality note: the 20 checkpoint definitions and Grade B/C rules are
unapproved placeholders (`[QE TO CONFIGURE]`), never approved quality
criteria — Quality configures real names/limits in the template editor. In
production they are seeded disabled+not required and cannot be published or
approved on; only demo mode (`SEED_DEMO_USERS=1`, non-production) enables
them, labelled `DEMO … [UNAPPROVED] [QE TO CONFIGURE]`. Until rules are
configured the system never auto-approves; complete inspections route to
Quality Engineer review.
