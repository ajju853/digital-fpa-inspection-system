"""SQM Phase 3: supplier scorecard configs (versioned, is_demo),
SCAR fields on ncr_records (ncr_kind/supplier/material_batch/
response due+summary/discipline/defect/effectiveness clean lots),
machine/area nullable for pre-production SCARs, CRITICAL tier,
SCAR overdue notification outbox. Additive; permissions seeded
by app.seed. Single linear chain on b2c3d4e5f6a7.

Revision ID: e6f7a8b9c0d1
Revises: b2c3d4e5f6a7
"""
import uuid
from datetime import datetime, timezone

from alembic import op
import sqlalchemy as sa


revision = 'e6f7a8b9c0d1'
down_revision = 'b2c3d4e5f6a7'
branch_labels = None
depends_on = None

DISCLAIMER = (
    "DEMO defaults (is_demo=True): tier bands, weights and the "
    "effectiveness clean-lot count are not plant SOP until the "
    "Quality Manager approves them with an SOP reference "
    "(approved_by / sop_ref). Scores are computed from decided "
    "IQC lots only; zero or below-minimum lots show No Data / "
    "UNRATED, never a fabricated score.")


def _extend_enum(table, column, type_name, values, new_value):
    bind = op.get_bind()
    if bind.dialect.name == 'postgresql':
        # PG >= 12 allows ADD VALUE inside a transaction as long
        # as the new value is not used in the same transaction.
        op.execute(
            f"ALTER TYPE {type_name} ADD VALUE IF NOT EXISTS "
            f"'{new_value}'")
    else:
        with op.batch_alter_table(table) as batch_op:
            batch_op.alter_column(
                column,
                existing_type=sa.Enum(*values, name=type_name),
                type_=sa.Enum(*(values + (new_value,)),
                              name=type_name),
                existing_nullable=False)


def upgrade():
    _extend_enum('suppliers', 'quality_tier',
                 'supplier_quality_tier',
                 ('A', 'B', 'C', 'UNRATED'), 'CRITICAL')
    _extend_enum('ncr_records', 'source_type', 'ncr_source_type',
                 ('FPA_NG', 'PATROL_NG', 'REPEAT_ALERT', 'MANUAL'),
                 'IQC_REJECT')
    _extend_enum('ncr_records', 'effectiveness_status',
                 'ncr_effectiveness_status',
                 ('NOT_CHECKED', 'PASS', 'FAIL'), 'MONITORING')

    op.create_table(
        'supplier_scorecard_configs',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('version_no', sa.Integer(), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=False),
        sa.Column('is_demo', sa.Boolean(), nullable=False),
        sa.Column('sop_ref', sa.String(length=128), nullable=True),
        sa.Column('disclaimer', sa.Text(), nullable=False),
        sa.Column('acceptance_weight', sa.Float(), nullable=False),
        sa.Column('scar_timeliness_weight', sa.Float(),
                  nullable=False),
        sa.Column('repeat_penalty_weight', sa.Float(),
                  nullable=False),
        sa.Column('tier_a_min', sa.Float(), nullable=False),
        sa.Column('tier_b_min', sa.Float(), nullable=False),
        sa.Column('tier_c_min', sa.Float(), nullable=False),
        sa.Column('min_lots', sa.Integer(), nullable=False),
        sa.Column('critical_reject_count', sa.Integer(),
                  nullable=False),
        sa.Column('effectiveness_clean_lots', sa.Integer(),
                  nullable=False),
        sa.Column('scar_response_days', sa.Integer(),
                  nullable=False),
        sa.Column('repeat_window_days', sa.Integer(),
                  nullable=False),
        sa.Column('repeat_threshold', sa.Integer(),
                  nullable=False),
        sa.Column('approved_by', sa.Uuid(), nullable=True),
        sa.Column('approved_at', sa.DateTime(timezone=True),
                  nullable=True),
        sa.Column('created_by', sa.Uuid(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True),
                  nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True),
                  nullable=False),
        sa.CheckConstraint(
            'acceptance_weight >= 0 AND '
            'scar_timeliness_weight >= 0 AND '
            'repeat_penalty_weight >= 0',
            name='ck_scorecard_weights_nonnegative'),
        sa.CheckConstraint(
            'tier_c_min >= 0 AND tier_c_min < tier_b_min AND '
            'tier_b_min < tier_a_min AND tier_a_min <= 100',
            name='ck_scorecard_tier_order'),
        sa.CheckConstraint(
            'min_lots >= 1 AND critical_reject_count >= 1 AND '
            'effectiveness_clean_lots >= 1 AND '
            'scar_response_days >= 1 AND repeat_window_days >= 1 '
            'AND repeat_threshold >= 2',
            name='ck_scorecard_counts_positive'),
        sa.ForeignKeyConstraint(['approved_by'], ['users.id']),
        sa.ForeignKeyConstraint(['created_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('version_no',
                            name='uq_scorecard_config_version'),
    )
    op.create_index('ix_scorecard_config_active',
                    'supplier_scorecard_configs', ['is_active'],
                    unique=False)
    configs = sa.table(
        'supplier_scorecard_configs',
        sa.column('id', sa.Uuid()),
        sa.column('version_no', sa.Integer()),
        sa.column('is_active', sa.Boolean()),
        sa.column('is_demo', sa.Boolean()),
        sa.column('disclaimer', sa.Text()),
        sa.column('acceptance_weight', sa.Float()),
        sa.column('scar_timeliness_weight', sa.Float()),
        sa.column('repeat_penalty_weight', sa.Float()),
        sa.column('tier_a_min', sa.Float()),
        sa.column('tier_b_min', sa.Float()),
        sa.column('tier_c_min', sa.Float()),
        sa.column('min_lots', sa.Integer()),
        sa.column('critical_reject_count', sa.Integer()),
        sa.column('effectiveness_clean_lots', sa.Integer()),
        sa.column('scar_response_days', sa.Integer()),
        sa.column('repeat_window_days', sa.Integer()),
        sa.column('repeat_threshold', sa.Integer()),
        sa.column('created_at', sa.DateTime(timezone=True)),
        sa.column('updated_at', sa.DateTime(timezone=True)),
    )
    op.bulk_insert(configs, [{
        'id': uuid.uuid4(), 'version_no': 1, 'is_active': True,
        'is_demo': True, 'disclaimer': DISCLAIMER,
        'acceptance_weight': 60.0, 'scar_timeliness_weight': 25.0,
        'repeat_penalty_weight': 15.0, 'tier_a_min': 95.0,
        'tier_b_min': 85.0, 'tier_c_min': 70.0, 'min_lots': 5,
        'critical_reject_count': 3, 'effectiveness_clean_lots': 3,
        'scar_response_days': 7, 'repeat_window_days': 30,
        'repeat_threshold': 2,
        'created_at': datetime.now(timezone.utc),
        'updated_at': datetime.now(timezone.utc),
    }])

    op.add_column('ncr_records', sa.Column(
        'ncr_kind',
        sa.Enum('INTERNAL_NCR', 'SUPPLIER_SCAR', name='ncr_kind'),
        server_default='INTERNAL_NCR', nullable=False))
    op.add_column('ncr_records',
                  sa.Column('supplier_id', sa.Uuid(),
                            nullable=True))
    op.add_column('ncr_records',
                  sa.Column('material_batch_id', sa.Uuid(),
                            nullable=True))
    op.add_column('ncr_records',
                  sa.Column('iqc_inspection_id', sa.Uuid(),
                            nullable=True))
    op.add_column('ncr_records', sa.Column(
        'scar_discipline',
        sa.Enum('QUICK_CAPA', 'FULL_8D', name='scar_discipline'),
        nullable=True))
    op.add_column('ncr_records', sa.Column(
        'defect_category', sa.String(length=255), nullable=True))
    op.add_column('ncr_records', sa.Column(
        'supplier_response_due_at', sa.DateTime(timezone=True),
        nullable=True))
    op.add_column('ncr_records', sa.Column(
        'supplier_response_summary', sa.Text(), nullable=True))
    op.add_column('ncr_records', sa.Column(
        'supplier_response_received_at',
        sa.DateTime(timezone=True), nullable=True))
    op.add_column('ncr_records', sa.Column(
        'supplier_response_logged_by', sa.Uuid(), nullable=True))
    op.add_column('ncr_records', sa.Column(
        'effectiveness_clean_lots_required', sa.Integer(),
        nullable=True))
    op.add_column('ncr_records', sa.Column(
        'effectiveness_clean_lots_count', sa.Integer(),
        server_default='0', nullable=False))
    op.add_column('ncr_records', sa.Column(
        'effectiveness_started_at', sa.DateTime(timezone=True),
        nullable=True))
    op.add_column('ncr_records', sa.Column(
        'reopened_count', sa.Integer(), server_default='0',
        nullable=False))
    with op.batch_alter_table('ncr_records') as batch_op:
        batch_op.alter_column('machine_id',
                              existing_type=sa.Uuid(),
                              nullable=True)
        batch_op.alter_column('area_id', existing_type=sa.Uuid(),
                              nullable=True)
        batch_op.create_foreign_key(
            'fk_ncr_records_supplier_id', 'suppliers',
            ['supplier_id'], ['id'])
        batch_op.create_foreign_key(
            'fk_ncr_records_material_batch_id', 'material_batches',
            ['material_batch_id'], ['id'])
        batch_op.create_foreign_key(
            'fk_ncr_records_iqc_inspection_id', 'iqc_inspections',
            ['iqc_inspection_id'], ['id'])
        batch_op.create_foreign_key(
            'fk_ncr_records_supplier_response_logged_by', 'users',
            ['supplier_response_logged_by'], ['id'])
    op.create_index('ix_ncr_kind_supplier_status', 'ncr_records',
                    ['ncr_kind', 'supplier_id', 'status'],
                    unique=False)
    op.create_index('ix_ncr_material_batch', 'ncr_records',
                    ['material_batch_id'], unique=False)

    op.create_table(
        'sqm_notification_outbox',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('dedupe_key', sa.String(length=255),
                  nullable=False),
        sa.Column('ncr_id', sa.Uuid(), nullable=False),
        sa.Column('kind',
                  sa.Enum('SCAR_OVERDUE', name='sqm_outbox_kind'),
                  nullable=False),
        sa.Column('target_role', sa.String(length=32),
                  nullable=False),
        sa.Column('title', sa.String(length=255), nullable=False),
        sa.Column('body', sa.Text(), nullable=False),
        sa.Column('status',
                  sa.Enum('PENDING', 'SENT', 'FAILED',
                          name='sqm_outbox_status'),
                  nullable=False),
        sa.Column('attempts', sa.Integer(), nullable=False),
        sa.Column('last_error', sa.Text(), nullable=True),
        sa.Column('sent_at', sa.DateTime(timezone=True),
                  nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True),
                  nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True),
                  nullable=False),
        sa.ForeignKeyConstraint(['ncr_id'], ['ncr_records.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('dedupe_key',
                            name='uq_sqm_outbox_dedupe'),
    )
    op.create_index('ix_sqm_outbox_status',
                    'sqm_notification_outbox',
                    ['status', 'created_at'], unique=False)
    op.create_index('ix_sqm_outbox_ncr', 'sqm_notification_outbox',
                    ['ncr_id'], unique=False)


def downgrade():
    op.drop_index('ix_sqm_outbox_ncr',
                  table_name='sqm_notification_outbox')
    op.drop_index('ix_sqm_outbox_status',
                  table_name='sqm_notification_outbox')
    op.drop_table('sqm_notification_outbox')
    op.drop_index('ix_ncr_material_batch', table_name='ncr_records')
    op.drop_index('ix_ncr_kind_supplier_status',
                  table_name='ncr_records')
    with op.batch_alter_table('ncr_records') as batch_op:
        batch_op.drop_constraint(
            'fk_ncr_records_supplier_response_logged_by',
            type_='foreignkey')
        batch_op.drop_constraint(
            'fk_ncr_records_iqc_inspection_id',
            type_='foreignkey')
        batch_op.drop_constraint(
            'fk_ncr_records_material_batch_id',
            type_='foreignkey')
        batch_op.drop_constraint('fk_ncr_records_supplier_id',
                                 type_='foreignkey')
        # Fails if SCAR rows (NULL machine) exist — delete/archive
        # SCARs before downgrading, by design.
        batch_op.alter_column('area_id', existing_type=sa.Uuid(),
                              nullable=False)
        batch_op.alter_column('machine_id',
                              existing_type=sa.Uuid(),
                              nullable=False)
    for column in ('reopened_count', 'effectiveness_started_at',
                   'effectiveness_clean_lots_count',
                   'effectiveness_clean_lots_required',
                   'supplier_response_logged_by',
                   'supplier_response_received_at',
                   'supplier_response_summary',
                   'supplier_response_due_at', 'defect_category',
                   'scar_discipline', 'iqc_inspection_id',
                   'material_batch_id', 'supplier_id', 'ncr_kind'):
        op.drop_column('ncr_records', column)
    op.drop_index('ix_scorecard_config_active',
                  table_name='supplier_scorecard_configs')
    op.drop_table('supplier_scorecard_configs')
    # Enum values added on PostgreSQL cannot be removed; they are
    # harmless unused values after downgrade.
