"""bulk import jobs, QR label downloads, machine/part detail extensions

Revision ID: 7900043d10a1
Revises: 85e88a1a1c71

Based on the latest committed head (85e88a1a1c71). Note: an uncommitted
migration cc30141910fa (dashboard covering indexes, also revising
85e88a1a1c71) exists in another agent's working tree; when both land,
Alembic will report two heads and a merge revision will be needed —
the two migrations touch disjoint objects, so the merge is trivial.

Tables:
- import_jobs: preview/commit audit trail for Excel bulk imports
  (parsed rows stored as JSON so commit applies exactly what was previewed).
- qr_label_downloads: QR label PDF generation history.
- machine_details / part_details: import-only extension fields
  (machine_type, location / product_category, customer_reference)
  kept out of description text.
"""
from alembic import op
import sqlalchemy as sa

revision = '7900043d10a1'
down_revision = '85e88a1a1c71'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'import_jobs',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('entity_type', sa.String(length=32), nullable=False),
        sa.Column('file_name', sa.String(length=255), nullable=False),
        sa.Column('file_sha256', sa.String(length=64), nullable=False),
        sa.Column('uploaded_by', sa.Uuid(), nullable=False),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('mode', sa.String(length=32), nullable=False),
        sa.Column('counts', sa.JSON(), nullable=False),
        sa.Column('errors', sa.JSON(), nullable=False),
        sa.Column('parsed_rows', sa.JSON(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('committed_at', sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "entity_type IN ('machines','parts','checkpoints')",
            name='ck_import_jobs_entity'),
        sa.CheckConstraint(
            "status IN ('PREVIEWED','COMMITTED','FAILED')",
            name='ck_import_jobs_status'),
        sa.CheckConstraint(
            "mode IN ('create_only','create_or_update')",
            name='ck_import_jobs_mode'),
        sa.ForeignKeyConstraint(['uploaded_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_import_jobs_uploader_created', 'import_jobs',
                    ['uploaded_by', 'created_at'])
    op.create_index('ix_import_jobs_sha_entity', 'import_jobs',
                    ['file_sha256', 'entity_type'])

    op.create_table(
        'qr_label_downloads',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('generated_by', sa.Uuid(), nullable=False),
        sa.Column('machine_ids', sa.JSON(), nullable=False),
        sa.Column('count', sa.Integer(), nullable=False),
        sa.Column('regenerated', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['generated_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_qr_label_downloads_user_created', 'qr_label_downloads',
                    ['generated_by', 'created_at'])

    op.create_table(
        'machine_details',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('machine_id', sa.Uuid(), nullable=False),
        sa.Column('machine_type', sa.String(length=128), nullable=True),
        sa.Column('location', sa.String(length=255), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['machine_id'], ['machines.id'],
                                ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('machine_id'),
    )
    op.create_index('ix_machine_details_machine_id', 'machine_details',
                    ['machine_id'])

    op.create_table(
        'part_details',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('part_id', sa.Uuid(), nullable=False),
        sa.Column('product_category', sa.String(length=128), nullable=True),
        sa.Column('customer_reference', sa.String(length=255), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['part_id'], ['parts.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('part_id'),
    )
    op.create_index('ix_part_details_part_id', 'part_details', ['part_id'])


def downgrade() -> None:
    op.drop_index('ix_part_details_part_id', table_name='part_details')
    op.drop_table('part_details')
    op.drop_index('ix_machine_details_machine_id', table_name='machine_details')
    op.drop_table('machine_details')
    op.drop_index('ix_qr_label_downloads_user_created',
                  table_name='qr_label_downloads')
    op.drop_table('qr_label_downloads')
    op.drop_index('ix_import_jobs_sha_entity', table_name='import_jobs')
    op.drop_index('ix_import_jobs_uploader_created', table_name='import_jobs')
    op.drop_table('import_jobs')
