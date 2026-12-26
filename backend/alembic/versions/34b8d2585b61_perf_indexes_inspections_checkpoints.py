"""perf indexes: inspection list/report ordering + checkpoint verdict counts

Revision ID: 34b8d2585b61
Revises: 8c032299a3f6

Measured root causes in docs/PERFORMANCE.md (Finding 3): list/report/
dashboard-recent ORDER BY created_at DESC did a full scan + temp B-tree
sort; machine/status filtered lists sorted after filtering; dashboard
OK/NG counts and NG pareto scanned inspection_checkpoints because the
existing index leads with checkpoint_id, not verdict.

PostgreSQL + SQLite compatible (DESC index columns supported by both).
"""
from alembic import op
import sqlalchemy as sa


revision = '34b8d2585b61'
down_revision = '8c032299a3f6'
branch_labels = None
depends_on = None


def upgrade():
    op.create_index('ix_insp_created_id', 'inspections',
                    [sa.desc('created_at'), sa.desc('id')], unique=False)
    op.create_index('ix_insp_machine_created', 'inspections',
                    ['machine_id', sa.desc('created_at')], unique=False)
    op.create_index('ix_insp_status_created', 'inspections',
                    ['status', sa.desc('created_at')], unique=False)
    op.create_index('ix_insp_cp_verdict_cp', 'inspection_checkpoints',
                    ['verdict', 'checkpoint_id'], unique=False)


def downgrade():
    op.drop_index('ix_insp_cp_verdict_cp', table_name='inspection_checkpoints')
    op.drop_index('ix_insp_status_created', table_name='inspections')
    op.drop_index('ix_insp_machine_created', table_name='inspections')
    op.drop_index('ix_insp_created_id', table_name='inspections')
