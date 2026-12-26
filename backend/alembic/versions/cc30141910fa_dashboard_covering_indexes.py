"""dashboard covering indexes: grouped dims + narrow verdict count

Revision ID: cc30141910fa
Revises: 85e88a1a1c71

Root cause (docs/PERFORMANCE.md, dashboard p95 @50k inspections on
SQLite 495ms vs 400ms budget): GET /dashboard/summary's two hot scans
were not index-only.

1. Grouped scan GROUP BY area_id, machine_id, inspector_id, status had
   no covering index; SQLite planned an index scan + per-row table
   lookups (~213ms @50k). ix_insp_dashboard_dims covers the GROUP BY
   columns in order plus created_at, so the QA-03 date-filtered variant
   also stays index-only.
2. PASS/NG verdict count scans ~845k index entries @50k (833k PASS +
   12k NG of 1M checkpoint rows); the existing (verdict, checkpoint_id)
   index carries a UUID in every entry (~100ms scan).
   ix_insp_cp_verdict_count is the narrow (verdict) index for counting;
   NG pareto / report NG-code queries keep using
   ix_insp_cp_verdict_cp, which they need for checkpoint_id.

PostgreSQL + SQLite compatible (plain B-tree indexes; PostgreSQL can
serve both as index-only scans subject to visibility-map state).
Trade-off: two more indexes to maintain on inspection/checkpoint
writes; plant scale (41 machines) makes the read win worth it, and
the verdict index is deliberately the narrowest possible.
"""
from alembic import op


revision = 'cc30141910fa'
down_revision = '85e88a1a1c71'
branch_labels = None
depends_on = None


def upgrade():
    op.create_index('ix_insp_dashboard_dims', 'inspections',
                    ['area_id', 'machine_id', 'inspector_id', 'status',
                     'created_at'], unique=False)
    op.create_index('ix_insp_cp_verdict_count', 'inspection_checkpoints',
                    ['verdict'], unique=False)


def downgrade():
    op.drop_index('ix_insp_cp_verdict_count',
                  table_name='inspection_checkpoints')
    op.drop_index('ix_insp_dashboard_dims', table_name='inspections')
