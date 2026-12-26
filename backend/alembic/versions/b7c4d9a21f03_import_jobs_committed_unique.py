"""partial unique index: one COMMITTED import job per exact file

Revision ID: b7c4d9a21f03
Revises: 7900043d10a1

Concurrent duplicate commit guard. The file-hash idempotency check in
bulk_import.preview_import / commit_import is check-then-act: two
concurrent commits of the same file both pass it, and the loser then
hit a row-level unique constraint (machines.code etc.) and got HTTP
500 IMPORT_FAILED -- or, in create_or_update mode where no row-level
constraint fires, could double-apply. This partial unique index makes
the database itself enforce "at most one COMMITTED job per
(uploaded_by, entity_type, file_sha256)"; the loser fails with
IntegrityError, which commit_import maps to a clean 409
IMPORT_DUPLICATE after rollback. PREVIEWED/FAILED jobs are
unconstrained, so re-preview and retry remain possible. Partial
indexes are supported by SQLite and Postgres; the model definition in
app/bulk_import_models.py carries the same index for create_all.

Note on heads: this revises 7900043d10a1 (bulk import + QR) only. The
known two-head situation with cc30141910fa (dashboard covering
indexes, also revising 85e88a1a1c71) and other agents' uncommitted
migrations is intentionally NOT merged here; a merge revision is
still required before `alembic upgrade head` at deploy time.

If a database somehow already contains two COMMITTED jobs for the
same (uploaded_by, entity_type, file_sha256) -- impossible through
the sequential API path, which has always rejected that -- index
creation will fail; resolve the duplicate job rows manually first
(no data is deleted by this migration).
"""
from alembic import op
import sqlalchemy as sa

revision = 'b7c4d9a21f03'
down_revision = '7900043d10a1'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        'uq_import_jobs_committed_file', 'import_jobs',
        ['uploaded_by', 'entity_type', 'file_sha256'], unique=True,
        sqlite_where=sa.text("status = 'COMMITTED'"),
        postgresql_where=sa.text("status = 'COMMITTED'"))


def downgrade() -> None:
    op.drop_index('uq_import_jobs_committed_file', table_name='import_jobs')
