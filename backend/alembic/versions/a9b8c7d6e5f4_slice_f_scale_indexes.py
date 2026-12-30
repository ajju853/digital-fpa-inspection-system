"""slice F scale indexes: dashboard fingerprint, FPA-kind, TV, search

Revision ID: a9b8c7d6e5f4
Revises: f0a1b2c3d4e5

Measured at 200 machines / 1000 parts / 10,000 inspections
(200,000 checkpoint rows) on an isolated SQLite copy:

- The dashboard summary cache fingerprint runs count+max(updated_at)
  on inspections / inspection_checkpoints / quality_reviews on EVERY
  request, cache hit included. max(updated_at) led no index, so a
  warm hit scanned all 200k checkpoint rows (~184ms SQL alone).
  (updated_at) indexes + split count/max queries make both
  index-only / index-end lookups.
- FPA-only checkpoint aggregates (dashboard OK/NG, NG pareto, R9)
  joined every checkpoint row to inspections just to test
  inspection_kind='FPA' (pareto join ~204ms vs 1.1ms index-only
  total; verdict join ~573ms vs ~19ms). They now take the
  index-only total and subtract the PATROL/CHANGEOVER rows;
  (inspection_kind, id) serves that subtraction scan.
- ix_insp_machine_created extended with (id DESC, inspection_kind):
  the TV latest-per-machine window scan becomes covering with no
  temp B-tree for the id tiebreak. Same name/prefix, so the
  machine-filtered list ordering is unchanged.
- ix_insp_register_search: register search scans in created order
  testing inspection_number/batch_lot/FK id-sets; covering so the
  LIKE scan never fetches table rows (~91ms -> ~7ms min @10k).

PostgreSQL + SQLite compatible. Downgrade restores the previous
ix_insp_machine_created shape.
"""
from alembic import op
import sqlalchemy as sa

revision = 'a9b8c7d6e5f4'
down_revision = 'f0a1b2c3d4e5'
branch_labels = None
depends_on = None

_INDEXES = (
    ('ix_insp_updated_at', 'inspections', ['updated_at']),
    ('ix_insp_kind_id', 'inspections', ['inspection_kind', 'id']),
    ('ix_insp_cp_updated_at', 'inspection_checkpoints', ['updated_at']),
    ('ix_review_updated_at', 'quality_reviews', ['updated_at']),
)


def upgrade():
    for name, table, columns in _INDEXES:
        op.create_index(name, table, columns, unique=False)
    op.drop_index('ix_insp_machine_created', table_name='inspections')
    op.create_index('ix_insp_machine_created', 'inspections',
                    ['machine_id', sa.desc('created_at'), sa.desc('id'),
                     'inspection_kind'], unique=False)
    op.create_index('ix_insp_register_search', 'inspections',
                    [sa.desc('created_at'), sa.desc('id'),
                     'inspection_number', 'batch_lot', 'machine_id',
                     'area_id', 'part_revision_id', 'inspector_id'],
                    unique=False)


def downgrade():
    op.drop_index('ix_insp_register_search', table_name='inspections')
    op.drop_index('ix_insp_machine_created', table_name='inspections')
    op.create_index('ix_insp_machine_created', 'inspections',
                    ['machine_id', sa.desc('created_at')], unique=False)
    for name, table, _columns in reversed(_INDEXES):
        op.drop_index(name, table_name=table)
