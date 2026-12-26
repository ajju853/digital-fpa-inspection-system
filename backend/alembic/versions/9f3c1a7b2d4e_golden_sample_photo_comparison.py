"""golden sample master photos + comparison evidence links

Revision ID: 9f3c1a7b2d4e
Revises: 85e88a1a1c71

Based on the latest committed head (85e88a1a1c71). Note: uncommitted
migrations 7900043d10a1 (bulk import) and cc30141910fa (dashboard indexes)
also revise 85e88a1a1c71 in other agents' working trees; when they land,
Alembic will report multiple heads and a merge revision will be needed —
all three migrations touch disjoint objects, so the merge is trivial.

Non-destructive: creates two new tables only; no existing table is altered
and no data is deleted or rewritten.

Tables:
- golden_samples: QE-managed master reference photo per part + part
  revision + view/angle, with revision number (unique per scope), draft /
  approved / superseded status, effective date and approval details.
- golden_comparison_evidence: link from a captured inspection photo (the
  untouched original) to the golden revision overlaid at capture time,
  with part / part-revision / machine / inspection linkage snapshotted.
"""
from alembic import op
import sqlalchemy as sa

revision = '9f3c1a7b2d4e'
down_revision = '85e88a1a1c71'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'golden_samples',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('part_id', sa.Uuid(), nullable=False),
        sa.Column('part_revision_id', sa.Uuid(), nullable=False),
        sa.Column('view_label', sa.String(length=128), nullable=False),
        sa.Column('revision_number', sa.Integer(), nullable=False),
        sa.Column('reference_description', sa.Text(), nullable=True),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('effective_date', sa.Date(), nullable=True),
        sa.Column('object_key', sa.String(length=512), nullable=False),
        sa.Column('original_filename', sa.String(length=255), nullable=True),
        sa.Column('content_type', sa.String(length=64), nullable=False),
        sa.Column('size_bytes', sa.BigInteger(), nullable=False),
        sa.Column('sha256', sa.String(length=64), nullable=True),
        sa.Column('created_by', sa.Uuid(), nullable=False),
        sa.Column('approved_by', sa.Uuid(), nullable=True),
        sa.Column('approved_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('superseded_by_id', sa.Uuid(), nullable=True),
        sa.Column('superseded_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('supersede_reason', sa.Text(), nullable=True),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('DRAFT','APPROVED','SUPERSEDED')",
                           name='ck_golden_sample_status'),
        sa.CheckConstraint(
            'size_bytes >= 0 AND size_bytes <= 10485760',
            name='ck_golden_sample_size'),
        sa.CheckConstraint('revision_number >= 1',
                           name='ck_golden_sample_revision_number'),
        sa.ForeignKeyConstraint(['approved_by'], ['users.id']),
        sa.ForeignKeyConstraint(['created_by'], ['users.id']),
        sa.ForeignKeyConstraint(['part_id'], ['parts.id']),
        sa.ForeignKeyConstraint(['part_revision_id'], ['part_revisions.id']),
        sa.ForeignKeyConstraint(['superseded_by_id'], ['golden_samples.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('object_key'),
        sa.UniqueConstraint('part_id', 'part_revision_id', 'view_label',
                            'revision_number',
                            name='uq_golden_sample_revision'),
    )
    op.create_index('ix_golden_samples_part_id', 'golden_samples', ['part_id'])
    op.create_index('ix_golden_samples_part_revision_id', 'golden_samples',
                    ['part_revision_id'])
    op.create_index('ix_golden_part_rev_status', 'golden_samples',
                    ['part_id', 'part_revision_id', 'status'])
    op.create_index('ix_golden_effective', 'golden_samples',
                    ['part_revision_id', 'status', 'effective_date'])

    op.create_table(
        'golden_comparison_evidence',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('inspection_id', sa.Uuid(), nullable=False),
        sa.Column('inspection_photo_id', sa.Uuid(), nullable=False),
        sa.Column('golden_sample_id', sa.Uuid(), nullable=False),
        sa.Column('golden_revision_number', sa.Integer(), nullable=False),
        sa.Column('view_label', sa.String(length=128), nullable=False),
        sa.Column('part_id', sa.Uuid(), nullable=False),
        sa.Column('part_revision_id', sa.Uuid(), nullable=False),
        sa.Column('machine_id', sa.Uuid(), nullable=False),
        sa.Column('captured_by', sa.Uuid(), nullable=False),
        sa.Column('overlay_settings', sa.JSON(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['captured_by'], ['users.id']),
        sa.ForeignKeyConstraint(['golden_sample_id'], ['golden_samples.id']),
        sa.ForeignKeyConstraint(['inspection_id'], ['inspections.id']),
        sa.ForeignKeyConstraint(['inspection_photo_id'],
                                ['inspection_photos.id']),
        sa.ForeignKeyConstraint(['machine_id'], ['machines.id']),
        sa.ForeignKeyConstraint(['part_id'], ['parts.id']),
        sa.ForeignKeyConstraint(['part_revision_id'], ['part_revisions.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('inspection_photo_id',
                            name='uq_golden_evidence_photo'),
    )
    op.create_index('ix_golden_evidence_inspection',
                    'golden_comparison_evidence',
                    ['inspection_id', 'created_at'])
    op.create_index('ix_golden_evidence_sample', 'golden_comparison_evidence',
                    ['golden_sample_id'])


def downgrade() -> None:
    op.drop_index('ix_golden_evidence_sample',
                  table_name='golden_comparison_evidence')
    op.drop_index('ix_golden_evidence_inspection',
                  table_name='golden_comparison_evidence')
    op.drop_table('golden_comparison_evidence')
    op.drop_index('ix_golden_effective', table_name='golden_samples')
    op.drop_index('ix_golden_part_rev_status', table_name='golden_samples')
    op.drop_index('ix_golden_samples_part_revision_id',
                  table_name='golden_samples')
    op.drop_index('ix_golden_samples_part_id', table_name='golden_samples')
    op.drop_table('golden_samples')
