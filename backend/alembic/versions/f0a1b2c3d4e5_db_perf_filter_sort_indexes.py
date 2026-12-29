"""db perf: indexes for confirmed filter/sort query shapes

Revision ID: f0a1b2c3d4e5
Revises: e6f7a8b9c0d1

Database-performance audit (models vs actual list/gate queries).
Each index serves a filter and/or ordering that no existing index
could serve because the filtered column led no index:

- audit_logs (created_at, id): default unfiltered / date-range /
  keyset-cursor audit list and hash-chain verification order by
  (created_at, id); existing audit indexes all lead with
  entity/actor/action, so the newest-first page scanned + sorted
  the append-only table. Plain ascending B-tree serves the DESC
  ordering by reverse scan on SQLite and PostgreSQL.
- ncr_records (part_id, created_at): NCR list + SQM SCAR aging
  filter part_id, order created_at.
- quarantine_records (part_id, created_at): containment list
  filters part_id alone (machine_part_batch leads with machine).
- fpa_requirements (status, created_at): requirements queue
  filters status ORDER BY created_at DESC LIMIT n (verified:
  single-status shape is index-ordered, no temp B-tree sort).
- import_jobs (entity_type, created_at): import history filters
  entity_type IN (...) ORDER BY created_at DESC over rows that
  carry large parsed_rows JSON.
- iqc_inspections (inspector_id, created_at): IQC list filters
  inspector_id, order created_at.

Additive only; no table/column changes. PostgreSQL + SQLite
compatible plain B-tree indexes.
"""
from alembic import op


revision = 'f0a1b2c3d4e5'
down_revision = 'e6f7a8b9c0d1'
branch_labels = None
depends_on = None

_INDEXES = (
    ('ix_audit_created_id', 'audit_logs', ['created_at', 'id']),
    ('ix_ncr_part_created', 'ncr_records', ['part_id', 'created_at']),
    ('ix_quarantine_part_created', 'quarantine_records',
     ['part_id', 'created_at']),
    ('ix_fpa_req_status_created', 'fpa_requirements',
     ['status', 'created_at']),
    ('ix_import_jobs_entity_created', 'import_jobs',
     ['entity_type', 'created_at']),
    ('ix_iqc_inspector_created', 'iqc_inspections',
     ['inspector_id', 'created_at']),
)


def upgrade():
    for name, table, columns in _INDEXES:
        op.create_index(name, table, columns, unique=False)


def downgrade():
    for name, table, _columns in reversed(_INDEXES):
        op.drop_index(name, table_name=table)
