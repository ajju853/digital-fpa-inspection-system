"""checkpoint translations + voice remarks (multi-language / voice)

Revision ID: f1a2b3c4d5e6
Revises: 85e88a1a1c71

Based on the latest committed head (85e88a1a1c71). Note: uncommitted
migrations from parallel work (7900043d10a1 bulk import/QR,
cc30141910fa dashboard indexes, both also revising 85e88a1a1c71) may
exist in the working tree; when they land together Alembic will report
multiple heads and a merge revision will be needed — the migrations
touch disjoint objects, so the merge is trivial.

Non-destructive: creates two new tables only.
- checkpoint_translations: display-only label/instruction per canonical
  checkpoint + language; never copied into inspection records.
- voice_remarks: inspector-reviewed transcript (verbatim, never
  translated), language, source, transcript-only audio flags, and a
  client_mutation_id for offline-queue idempotency.
"""
from alembic import op
import sqlalchemy as sa

revision = 'f1a2b3c4d5e6'
down_revision = '85e88a1a1c71'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'checkpoint_translations',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('checkpoint_id', sa.Uuid(), nullable=False),
        sa.Column('language_code', sa.String(length=5), nullable=False),
        sa.Column('label', sa.String(length=255), nullable=False),
        sa.Column('instruction', sa.Text(), nullable=True),
        sa.Column('acceptance_criteria', sa.Text(), nullable=True),
        sa.Column('is_reviewed', sa.Boolean(), nullable=False),
        sa.Column('updated_by', sa.Uuid(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint('length(language_code) BETWEEN 2 AND 5',
                           name='ck_cp_translation_lang_len'),
        sa.ForeignKeyConstraint(['checkpoint_id'], ['checkpoints.id'],
                                ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['updated_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('checkpoint_id', 'language_code',
                            name='uq_cp_translation_lang'),
    )
    op.create_index('ix_cp_translation_lang', 'checkpoint_translations',
                    ['language_code'])
    op.create_index(op.f('ix_checkpoint_translations_checkpoint_id'),
                    'checkpoint_translations', ['checkpoint_id'])

    op.create_table(
        'voice_remarks',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('inspection_id', sa.Uuid(), nullable=False),
        sa.Column('checkpoint_id', sa.Uuid(), nullable=False),
        sa.Column('inspector_id', sa.Uuid(), nullable=False),
        sa.Column('transcript', sa.Text(), nullable=False),
        sa.Column('language_code', sa.String(length=5), nullable=False),
        sa.Column('source', sa.String(length=16), nullable=False),
        sa.Column('audio_stored', sa.Boolean(), nullable=False),
        sa.Column('audio_object_key', sa.String(length=512), nullable=True),
        sa.Column('client_mutation_id', sa.String(length=128), nullable=True),
        sa.Column('client_created_at', sa.DateTime(timezone=True),
                  nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint('length(language_code) BETWEEN 2 AND 5',
                           name='ck_voice_remark_lang_len'),
        sa.CheckConstraint("source IN ('VOICE','MANUAL')",
                           name='ck_voice_remark_source'),
        sa.CheckConstraint('length(trim(transcript)) > 0',
                           name='ck_voice_remark_transcript_nonempty'),
        sa.ForeignKeyConstraint(['inspection_id'], ['inspections.id'],
                                ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['checkpoint_id'], ['checkpoints.id']),
        sa.ForeignKeyConstraint(['inspector_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('inspector_id', 'client_mutation_id',
                            name='uq_voice_remark_client_mutation'),
    )
    op.create_index('ix_voice_remark_inspection', 'voice_remarks',
                    ['inspection_id', 'created_at'])
    op.create_index('ix_voice_remark_checkpoint', 'voice_remarks',
                    ['checkpoint_id'])
    op.create_index(op.f('ix_voice_remarks_inspector_id'), 'voice_remarks',
                    ['inspector_id'])


def downgrade() -> None:
    op.drop_index(op.f('ix_voice_remarks_inspector_id'),
                  table_name='voice_remarks')
    op.drop_index('ix_voice_remark_checkpoint', table_name='voice_remarks')
    op.drop_index('ix_voice_remark_inspection', table_name='voice_remarks')
    op.drop_table('voice_remarks')
    op.drop_index(op.f('ix_checkpoint_translations_checkpoint_id'),
                  table_name='checkpoint_translations')
    op.drop_index('ix_cp_translation_lang',
                  table_name='checkpoint_translations')
    op.drop_table('checkpoint_translations')
