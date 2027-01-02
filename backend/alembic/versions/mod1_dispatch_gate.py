"""Module 1: Dispatch & Label Verification Gate.

Revision ID: mod1_dispatch_gate
Revises: loadfix_ai_indexes

Additive: dispatch_sessions / dispatch_scans / dispatch_waivers
(indexed FKs, unique dispatch_no + client_event_id, four-eyes CHECK
approved_by <> scanned_by on the waiver's denormalized scanned_by,
reason length >= 15 CHECK) plus widening ck_ai_doc_source_type to
include 'DISPATCH_SCAN' for the AI extractor allowlist. SQLite +
PostgreSQL safe (batch mode for the CHECK swap). Downgrade removes
DISPATCH_SCAN index rows first so the narrower CHECK can return.
"""
from alembic import op
import sqlalchemy as sa

revision = 'mod1_dispatch_gate'
down_revision = 'loadfix_ai_indexes'
branch_labels = None
depends_on = None

_OLD_CHECK = ("source_type IN ('TEMPLATE','GOLDEN','GAUGE',"
              "'INSPECTION','NCR','SCAR','GRN','SOP')")
_NEW_CHECK = ("source_type IN ('TEMPLATE','GOLDEN','GAUGE',"
              "'INSPECTION','NCR','SCAR','GRN','SOP','DISPATCH_SCAN')")


def _swap_source_check(new_sql):
    bind = op.get_bind()
    if 'ai_documents' not in sa.inspect(bind).get_table_names():
        return
    with op.batch_alter_table('ai_documents') as batch:
        batch.drop_constraint('ck_ai_doc_source_type', type_='check')
        batch.create_check_constraint('ck_ai_doc_source_type', new_sql)


def upgrade():
    _swap_source_check(_NEW_CHECK)
    op.create_table(
        'dispatch_sessions',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('dispatch_no', sa.String(length=20), nullable=False),
        sa.Column('customer_name', sa.String(length=255),
                  nullable=False),
        sa.Column('dock_code', sa.String(length=64), nullable=False),
        sa.Column('expected_part_id', sa.Uuid(), nullable=False),
        sa.Column('expected_revision_id', sa.Uuid(), nullable=False),
        sa.Column('expected_qty', sa.Integer(), nullable=False),
        sa.Column('status', sa.Enum(
            'OPEN', 'VERIFIED', 'BLOCKED', 'CLOSED',
            name='dispatch_session_status'), nullable=False),
        sa.Column('created_by', sa.Uuid(), nullable=False),
        sa.Column('closed_by', sa.Uuid(), nullable=True),
        sa.Column('closed_at', sa.DateTime(timezone=True),
                  nullable=True),
        sa.Column('is_demo', sa.Boolean(), server_default='0',
                  nullable=False),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True),
                  nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True),
                  nullable=False),
        sa.CheckConstraint('expected_qty > 0',
                           name='ck_dispatch_expected_qty'),
        sa.ForeignKeyConstraint(['closed_by'], ['users.id']),
        sa.ForeignKeyConstraint(['created_by'], ['users.id']),
        sa.ForeignKeyConstraint(['expected_part_id'], ['parts.id']),
        sa.ForeignKeyConstraint(['expected_revision_id'],
                                ['part_revisions.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('dispatch_no', name='uq_dispatch_no'),
    )
    op.create_index('ix_dispatch_status_created', 'dispatch_sessions',
                    ['status', 'created_at'])
    op.create_index('ix_dispatch_dock_created', 'dispatch_sessions',
                    ['dock_code', 'created_at'])
    op.create_index('ix_dispatch_part_created', 'dispatch_sessions',
                    ['expected_part_id', 'created_at'])
    op.create_index('ix_dispatch_revision', 'dispatch_sessions',
                    ['expected_revision_id'])
    op.create_index('ix_dispatch_created_by', 'dispatch_sessions',
                    ['created_by'])

    op.create_table(
        'dispatch_scans',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('session_id', sa.Uuid(), nullable=False),
        sa.Column('client_event_id', sa.String(length=128),
                  nullable=False),
        sa.Column('internal_lot_code', sa.String(length=128),
                  nullable=False),
        sa.Column('customer_label_raw', sa.Text(), nullable=False),
        sa.Column('parsed_part_no', sa.String(length=64),
                  nullable=True),
        sa.Column('parsed_rev', sa.String(length=32), nullable=True),
        sa.Column('parsed_qty', sa.Integer(), nullable=True),
        sa.Column('verdict', sa.Enum(
            'OK', 'BLOCK', 'WAIVED', name='dispatch_scan_verdict'),
            nullable=False),
        sa.Column('blocking_reasons', sa.JSON(), nullable=False),
        sa.Column('material_batch_id', sa.Uuid(), nullable=True),
        sa.Column('scanned_by', sa.Uuid(), nullable=False),
        sa.Column('scanned_at', sa.DateTime(timezone=True),
                  nullable=False),
        sa.CheckConstraint('parsed_qty IS NULL OR parsed_qty > 0',
                           name='ck_dispatch_scan_parsed_qty'),
        sa.ForeignKeyConstraint(['material_batch_id'],
                                ['material_batches.id']),
        sa.ForeignKeyConstraint(['scanned_by'], ['users.id']),
        sa.ForeignKeyConstraint(['session_id'],
                                ['dispatch_sessions.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('client_event_id',
                            name='uq_dispatch_scan_client_event'),
    )
    op.create_index('ix_dispatch_scan_session', 'dispatch_scans',
                    ['session_id', 'scanned_at'])
    op.create_index('ix_dispatch_scan_verdict', 'dispatch_scans',
                    ['verdict', 'scanned_at'])
    op.create_index('ix_dispatch_scan_material_batch',
                    'dispatch_scans', ['material_batch_id'])
    op.create_index('ix_dispatch_scan_scanned_by', 'dispatch_scans',
                    ['scanned_by'])
    op.create_index('ix_dispatch_scan_lot', 'dispatch_scans',
                    ['internal_lot_code'])

    op.create_table(
        'dispatch_waivers',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('scan_id', sa.Uuid(), nullable=False),
        sa.Column('reason', sa.Text(), nullable=False),
        sa.Column('approved_by', sa.Uuid(), nullable=False),
        sa.Column('scanned_by', sa.Uuid(), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True),
                  nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True),
                  nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True),
                  nullable=False),
        sa.CheckConstraint('approved_by <> scanned_by',
                           name='ck_dispatch_waiver_four_eyes'),
        sa.CheckConstraint('length(reason) >= 15',
                           name='ck_dispatch_waiver_reason_len'),
        sa.ForeignKeyConstraint(['approved_by'], ['users.id']),
        sa.ForeignKeyConstraint(['scan_id'], ['dispatch_scans.id']),
        sa.ForeignKeyConstraint(['scanned_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('scan_id', name='uq_dispatch_waiver_scan'),
    )
    op.create_index('ix_dispatch_waiver_approved_by',
                    'dispatch_waivers', ['approved_by'])
    op.create_index('ix_dispatch_waiver_scanned_by',
                    'dispatch_waivers', ['scanned_by'])


def downgrade():
    op.drop_index('ix_dispatch_waiver_scanned_by',
                  table_name='dispatch_waivers')
    op.drop_index('ix_dispatch_waiver_approved_by',
                  table_name='dispatch_waivers')
    op.drop_table('dispatch_waivers')
    op.drop_index('ix_dispatch_scan_lot', table_name='dispatch_scans')
    op.drop_index('ix_dispatch_scan_scanned_by',
                  table_name='dispatch_scans')
    op.drop_index('ix_dispatch_scan_material_batch',
                  table_name='dispatch_scans')
    op.drop_index('ix_dispatch_scan_verdict',
                  table_name='dispatch_scans')
    op.drop_index('ix_dispatch_scan_session',
                  table_name='dispatch_scans')
    op.drop_table('dispatch_scans')
    op.drop_index('ix_dispatch_created_by',
                  table_name='dispatch_sessions')
    op.drop_index('ix_dispatch_revision',
                  table_name='dispatch_sessions')
    op.drop_index('ix_dispatch_part_created',
                  table_name='dispatch_sessions')
    op.drop_index('ix_dispatch_dock_created',
                  table_name='dispatch_sessions')
    op.drop_index('ix_dispatch_status_created',
                  table_name='dispatch_sessions')
    op.drop_table('dispatch_sessions')
    bind = op.get_bind()
    if 'ai_documents' in sa.inspect(bind).get_table_names():
        bind.execute(sa.text(
            "DELETE FROM ai_documents "
            "WHERE source_type = 'DISPATCH_SCAN'"))
    _swap_source_check(_OLD_CHECK)
