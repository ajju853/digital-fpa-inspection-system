#!/bin/sh
# SEC-FPA-007: least-privilege Postgres roles.
#
# Runs automatically ONLY on first init of an empty pgdata volume
# (mounted at /docker-entrypoint-initdb.d). For an EXISTING volume, run
# once manually against the live db (idempotent; also transfers ownership
# of pre-existing public tables/sequences/views to fpa_migrator):
#
#   docker compose exec db sh /docker-entrypoint-initdb.d/01-roles.sh
#
# (role passwords come from the db container env: FPA_*_PASSWORD).
# After this, the compose `migrate` service applies table grants via
# scripts/apply_db_grants.py on every deploy.
set -eu

: "${FPA_MIGRATOR_PASSWORD:?FPA_MIGRATOR_PASSWORD must be set}"
: "${FPA_APP_PASSWORD:?FPA_APP_PASSWORD must be set}"
: "${FPA_BACKUP_PASSWORD:?FPA_BACKUP_PASSWORD must be set}"

psql -v ON_ERROR_STOP=1 \
     --username "${POSTGRES_USER:-fpa}" --dbname "${POSTGRES_DB:-fpa}" \
     -v migrator_pw="$FPA_MIGRATOR_PASSWORD" \
     -v app_pw="$FPA_APP_PASSWORD" \
     -v backup_pw="$FPA_BACKUP_PASSWORD" <<'SQL'
-- Create roles if missing (passwords set/rotated below either way).
SELECT 'CREATE ROLE fpa_migrator LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION'
 WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'fpa_migrator') \gexec
SELECT 'CREATE ROLE fpa_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION'
 WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'fpa_app') \gexec
SELECT 'CREATE ROLE fpa_backup LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION'
 WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'fpa_backup') \gexec

ALTER ROLE fpa_migrator PASSWORD :'migrator_pw';
ALTER ROLE fpa_app      PASSWORD :'app_pw';
ALTER ROLE fpa_backup   PASSWORD :'backup_pw';

-- Nobody gets in via PUBLIC; only the three named roles may connect.
REVOKE ALL ON DATABASE fpa FROM PUBLIC;
GRANT CONNECT ON DATABASE fpa TO fpa_migrator, fpa_app, fpa_backup;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE, CREATE ON SCHEMA public TO fpa_migrator;
GRANT USAGE ON SCHEMA public TO fpa_app, fpa_backup;

-- Backup role: read everything (pg_dump), write nothing.
GRANT pg_read_all_data TO fpa_backup;

-- Future tables/sequences created by migrations (owner fpa_migrator):
-- app gets DML, backup gets SELECT. audit_logs UPDATE/DELETE/TRUNCATE is
-- re-revoked for fpa_app after every migration by apply_db_grants.py
-- (default privileges cannot exclude a single table).
ALTER DEFAULT PRIVILEGES FOR ROLE fpa_migrator IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO fpa_app;
ALTER DEFAULT PRIVILEGES FOR ROLE fpa_migrator IN SCHEMA public
  GRANT SELECT ON TABLES TO fpa_backup;
ALTER DEFAULT PRIVILEGES FOR ROLE fpa_migrator IN SCHEMA public
  GRANT USAGE, SELECT ON SEQUENCES TO fpa_app, fpa_backup;

-- Existing-volume upgrade path: objects created while the app ran as the
-- superuser must change owner so fpa_migrator can alter them and the
-- grants above take effect. No-op on a fresh volume.
DO $$
DECLARE r record;
BEGIN
  FOR r IN SELECT tablename FROM pg_tables WHERE schemaname = 'public' LOOP
    EXECUTE format('ALTER TABLE public.%I OWNER TO fpa_migrator', r.tablename);
  END LOOP;
  FOR r IN SELECT sequence_name FROM information_schema.sequences
           WHERE sequence_schema = 'public' LOOP
    EXECUTE format('ALTER SEQUENCE public.%I OWNER TO fpa_migrator', r.sequence_name);
  END LOOP;
  FOR r IN SELECT viewname FROM pg_views WHERE schemaname = 'public' LOOP
    EXECUTE format('ALTER VIEW public.%I OWNER TO fpa_migrator', r.viewname);
  END LOOP;
END $$;
SQL
echo "01-roles.sh: fpa_migrator/fpa_app/fpa_backup roles ready"
