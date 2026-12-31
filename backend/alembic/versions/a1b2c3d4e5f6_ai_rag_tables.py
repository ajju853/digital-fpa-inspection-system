"""AI RAG Gemma3 Copilot: 4 additive tables (ai_documents,
ai_chunks, ai_index_outbox, ai_interactions).

Revision ID: a1b2c3d4e5f6
Revises: a9b8c7d6e5f4

Blueprint v1.0 named f0a1b2c3d4e5 as the base; the actual head at
build time is a9b8c7d6e5f4 (slice-F scale indexes), so this
migration descends from a9b8c7d6e5f4. Additive only: zero changes
to core tables, AI_ENABLED=0 default, downgrade drops only the
four AI tables. PostgreSQL + SQLite compatible.
"""
from alembic import op
import sqlalchemy as sa

revision = 'a1b2c3d4e5f6'
down_revision = 'a9b8c7d6e5f4'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'ai_documents',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('source_type', sa.String(length=32), nullable=False),
        sa.Column('source_id', sa.String(length=128), nullable=False),
        sa.Column('title', sa.String(length=512), nullable=False),
        sa.Column('rev_code', sa.String(length=64), nullable=True),
        sa.Column('sha256', sa.String(length=64), nullable=False),
        sa.Column('role_scope', sa.String(length=255), nullable=False),
        sa.Column('owner_id', sa.Uuid(), nullable=True),
        sa.Column('machine_id', sa.Uuid(), nullable=True),
        sa.Column('part_id', sa.Uuid(), nullable=True),
        sa.Column('internal_route', sa.String(length=255), nullable=True),
        sa.Column('is_current', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "source_type IN ('TEMPLATE','GOLDEN','GAUGE','INSPECTION',"
            "'NCR','SCAR','GRN')", name='ck_ai_doc_source_type'),
        sa.ForeignKeyConstraint(['machine_id'], ['machines.id']),
        sa.ForeignKeyConstraint(['owner_id'], ['users.id']),
        sa.ForeignKeyConstraint(['part_id'], ['parts.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('source_type', 'source_id', 'sha256',
                            name='uq_ai_doc_source_sha'),
    )
    op.create_index('ix_ai_doc_current_source', 'ai_documents',
                    ['is_current', 'source_type'])
    op.create_index('ix_ai_doc_machine_part', 'ai_documents',
                    ['machine_id', 'part_id'])
    op.create_index('ix_ai_doc_source_current', 'ai_documents',
                    ['source_type', 'source_id', 'is_current'])
    op.create_table(
        'ai_chunks',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('document_id', sa.Uuid(), nullable=False),
        sa.Column('chunk_idx', sa.Integer(), nullable=False),
        sa.Column('text', sa.Text(), nullable=False),
        sa.Column('section_ref', sa.String(length=255), nullable=True),
        sa.Column('token_count', sa.Integer(), nullable=False),
        sa.Column('embed_model', sa.String(length=128), nullable=True),
        sa.Column('embedding', sa.JSON(), nullable=True),
        sa.Column('vector_ref', sa.String(length=255), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['document_id'], ['ai_documents.id'],
                                ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('document_id', 'chunk_idx',
                            name='uq_ai_chunk_doc_idx'),
    )
    op.create_index('ix_ai_chunk_document', 'ai_chunks', ['document_id'])
    op.create_table(
        'ai_index_outbox',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('event_type', sa.String(length=64), nullable=False),
        sa.Column('entity_type', sa.String(length=64), nullable=False),
        sa.Column('entity_id', sa.String(length=128), nullable=False),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('attempts', sa.Integer(), nullable=False),
        sa.Column('locked_until', sa.DateTime(timezone=True), nullable=True),
        sa.Column('last_error', sa.Text(), nullable=True),
        sa.Column('payload', sa.JSON(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('PENDING','PROCESSING','DONE','FAILED')",
            name='ck_ai_outbox_status'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_ai_outbox_entity', 'ai_index_outbox',
                    ['entity_type', 'entity_id'])
    op.create_index('ix_ai_outbox_status_locked', 'ai_index_outbox',
                    ['status', 'locked_until'])
    op.create_table(
        'ai_interactions',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('user_id', sa.Uuid(), nullable=False),
        sa.Column('role', sa.String(length=32), nullable=False),
        sa.Column('mode', sa.String(length=32), nullable=False),
        sa.Column('query_hash', sa.String(length=64), nullable=False),
        sa.Column('query_len', sa.Integer(), nullable=False),
        sa.Column('cited_doc_ids', sa.JSON(), nullable=False),
        sa.Column('model', sa.String(length=128), nullable=True),
        sa.Column('refused', sa.Boolean(), nullable=False),
        sa.Column('latency_ms', sa.Integer(), nullable=False),
        sa.Column('score', sa.Float(), nullable=True),
        sa.Column('feedback', sa.String(length=8), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_ai_interaction_mode_created', 'ai_interactions',
                    ['mode', 'created_at'])
    op.create_index('ix_ai_interaction_user_created', 'ai_interactions',
                    ['user_id', 'created_at'])


def downgrade():
    op.drop_index('ix_ai_interaction_user_created',
                  table_name='ai_interactions')
    op.drop_index('ix_ai_interaction_mode_created',
                  table_name='ai_interactions')
    op.drop_table('ai_interactions')
    op.drop_index('ix_ai_outbox_status_locked',
                  table_name='ai_index_outbox')
    op.drop_index('ix_ai_outbox_entity', table_name='ai_index_outbox')
    op.drop_table('ai_index_outbox')
    op.drop_index('ix_ai_chunk_document', table_name='ai_chunks')
    op.drop_table('ai_chunks')
    op.drop_index('ix_ai_doc_source_current', table_name='ai_documents')
    op.drop_index('ix_ai_doc_machine_part', table_name='ai_documents')
    op.drop_index('ix_ai_doc_current_source', table_name='ai_documents')
    op.drop_table('ai_documents')
