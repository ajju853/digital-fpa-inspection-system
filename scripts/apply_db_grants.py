#!/usr/bin/env python3
"""SEC-FPA-007: post-migration least-privilege grants (idempotent).

Run by the compose `migrate` service as fpa_migrator (DATABASE_URL) right
after `alembic upgrade head`, on every deploy:

* fpa_app: SELECT/INSERT/UPDATE/DELETE on all tables EXCEPT audit_logs,
  where it gets INSERT/SELECT only (append-only audit trail: a compromised
  app role cannot rewrite or erase history).
* fpa_backup: SELECT on all tables (plus pg_read_all_data from init).
* Sequences: USAGE/SELECT for app+backup.

Default privileges (scripts/db-init/01-roles.sh) already cover new tables;
this step exists because default privileges cannot exclude audit_logs, and
to repair grants on pre-existing tables. `--dry-run` prints the SQL.
"""
import os
import sys

STATEMENTS = [
    "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO fpa_app",
    "REVOKE UPDATE, DELETE, TRUNCATE ON TABLE public.audit_logs FROM fpa_app",
    "GRANT SELECT, INSERT ON TABLE public.audit_logs TO fpa_app",
    "GRANT SELECT ON ALL TABLES IN SCHEMA public TO fpa_backup",
    "GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO fpa_app, fpa_backup",
    # The app must never gain DDL through PUBLIC/schema leftovers.
    "REVOKE CREATE ON SCHEMA public FROM fpa_app, fpa_backup",
]


def main() -> int:
    if "--dry-run" in sys.argv:
        for stmt in STATEMENTS:
            print(stmt + ";")
        return 0
    url = os.environ.get("DATABASE_URL", "")
    if not url.startswith("postgresql"):
        print("apply_db_grants: DATABASE_URL must be a PostgreSQL URL "
              "(run as fpa_migrator)", file=sys.stderr)
        return 2
    if "fpa_migrator" not in url:
        print("apply_db_grants: refusing to run as a non-migrator role",
              file=sys.stderr)
        return 2
    from sqlalchemy import create_engine, text

    engine = create_engine(url)
    with engine.begin() as conn:
        for stmt in STATEMENTS:
            conn.execute(text(stmt))
    print(f"apply_db_grants: applied {len(STATEMENTS)} statements")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
