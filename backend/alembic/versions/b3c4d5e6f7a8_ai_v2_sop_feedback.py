"""AI V2: SOP Vault + feedback tickets; ai_documents gains 'SOP'.

Revision ID: b3c4d5e6f7a8
Revises: a1b2c3d4e5f6

NOTE: the V2 brief named this revision b2c3d4e5f6a7, but that id is
already taken by b2c3d4e5f6a7_sqm_phase2_iqc_quarantine_release_gate
(down_revision a0b1c2d3e4f5, ancestor of the AI head). Reusing it
would corrupt the Alembic graph, so this migration is b3c4d5e6f7a8
descending from the AI head a1b2c3d4e5f6.

Additive: sop_documents / sop_versions / ai_feedback_tickets plus
widening ck_ai_doc_source_type to include 'SOP' via batch mode
(SQLite table-rebuild safe, PostgreSQL plain ALTER). Downgrade
removes SOP index rows first so the narrower CHECK can be restored.
"""
from alembic import op
import sqlalchemy as sa

revision = 'b3c4d5e6f7a8'
down_revision = 'a1b2c3d4e5f6'
branch_labels = None
depends_on = None

_OLD_CHECK = ("source_type IN ('TEMPLATE','GOLDEN','GAUGE',"
              "'INSPECTION','NCR','SCAR','GRN')")
_NEW_CHECK = ("source_type IN ('TEMPLATE','GOLDEN','GAUGE',"
              "'INSPECTION','NCR','SCAR','GRN','SOP')")


def _swap_source_check(new_sql):
    with op.batch_alter_table('ai_documents') as batch:
        batch.drop_constraint('ck_ai_doc_source_type', type_='check')
        batch.create_check_constraint('ck_ai_doc_source_type', new_sql)


def upgrade():
    _swap_source_check(_NEW_CHECK)
    op.create_table(
        'sop_documents',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('doc_code', sa.String(length=64), nullable=False),
        sa.Column('title', sa.String(length=512), nullable=False),
        sa.Column('category', sa.String(length=128), nullable=True),
        sa.Column('machine_id', sa.Uuid(), nullable=True),
        sa.Column('part_id', sa.Uuid(), nullable=True),
        sa.Column('role_scope', sa.String(length=255), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True),
                  nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True),
                  nullable=False),
        sa.ForeignKeyConstraint(['machine_id'], ['machines.id']),
        sa.ForeignKeyConstraint(['part_id'], ['parts.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('doc_code', name='uq_sop_doc_code'),
    )
    op.create_index('ix_sop_doc_active_category', 'sop_documents',
                    ['is_active', 'category'])
    op.create_index('ix_sop_doc_machine_part', 'sop_documents',
                    ['machine_id', 'part_id'])
    op.create_table(
        'sop_versions',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('sop_document_id', sa.Uuid(), nullable=False),
        sa.Column('rev_code', sa.String(length=64), nullable=False),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('file_path', sa.String(length=512), nullable=False),
        sa.Column('sha256', sa.String(length=64), nullable=False),
        sa.Column('page_count', sa.Integer(), nullable=False),
        sa.Column('parser', sa.String(length=16), nullable=False),
        sa.Column('extracted_text', sa.Text(), nullable=True),
        sa.Column('uploaded_by', sa.Uuid(), nullable=False),
        sa.Column('approved_by', sa.Uuid(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True),
                  nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True),
                  nullable=False),
        sa.CheckConstraint(
            "status IN ('DRAFT','OCR_CHECK','PENDING','APPROVED',"
            "'ARCHIVED')", name='ck_sop_version_status'),
        sa.CheckConstraint("parser IN ('PYPDF','OCR')",
                           name='ck_sop_version_parser'),
        sa.ForeignKeyConstraint(['approved_by'], ['users.id']),
        sa.ForeignKeyConstraint(['sop_document_id'],
                                ['sop_documents.id'],
                                ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['uploaded_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('sop_document_id', 'rev_code',
                            name='uq_sop_version_doc_rev'),
    )
    op.create_index('ix_sop_version_doc_status', 'sop_versions',
                    ['sop_document_id', 'status'])
    op.create_table(
        'ai_feedback_tickets',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('interaction_id', sa.Uuid(), nullable=False),
        sa.Column('reason_code', sa.String(length=32), nullable=False),
        sa.Column('role', sa.String(length=32), nullable=False),
        sa.Column('machine_id', sa.Uuid(), nullable=True),
        sa.Column('part_id', sa.Uuid(), nullable=True),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('resolved_by', sa.Uuid(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True),
                  nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True),
                  nullable=False),
        sa.CheckConstraint(
            "reason_code IN ('MISSING_SOP','OUTDATED_REV','LANGUAGE',"
            "'UNHELPFUL')", name='ck_ai_feedback_reason'),
        sa.CheckConstraint("status IN ('OPEN','RESOLVED')",
                           name='ck_ai_feedback_status'),
        sa.ForeignKeyConstraint(['interaction_id'],
                                ['ai_interactions.id']),
        sa.ForeignKeyConstraint(['machine_id'], ['machines.id']),
        sa.ForeignKeyConstraint(['part_id'], ['parts.id']),
        sa.ForeignKeyConstraint(['resolved_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_ai_feedback_interaction',
                    'ai_feedback_tickets', ['interaction_id'])
    op.create_index('ix_ai_feedback_status_created',
                    'ai_feedback_tickets', ['status', 'created_at'])


def downgrade():
    op.drop_index('ix_ai_feedback_status_created',
                  table_name='ai_feedback_tickets')
    op.drop_index('ix_ai_feedback_interaction',
                  table_name='ai_feedback_tickets')
    op.drop_table('ai_feedback_tickets')
    op.drop_index('ix_sop_version_doc_status',
                  table_name='sop_versions')
    op.drop_table('sop_versions')
    op.drop_index('ix_sop_doc_machine_part', table_name='sop_documents')
    op.drop_index('ix_sop_doc_active_category',
                  table_name='sop_documents')
    op.drop_table('sop_documents')
    # SOP index rows cannot exist under the old CHECK; remove them
    # (chunks first: FK enforcement may be off during migration).
    op.execute(
        "DELETE FROM ai_chunks WHERE document_id IN "
        "(SELECT id FROM ai_documents WHERE source_type = 'SOP')")
    op.execute("DELETE FROM ai_documents WHERE source_type = 'SOP'")
    _swap_source_check(_OLD_CHECK)
