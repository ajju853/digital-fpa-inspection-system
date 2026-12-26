"""change-trigger FPA tables (production changes, FPA requirements, config)

Revision ID: a1f9c2d4e6b7
Revises: 85e88a1a1c71

Non-destructive: creates three new tables only. No existing table, row or
approved FPA is altered or deleted. down_revision is the last committed
head at authoring time; parallel feature migrations branching from the
same head will need an Alembic merge revision when integrated.
"""
from alembic import op
import sqlalchemy as sa


revision = 'a1f9c2d4e6b7'
down_revision = '85e88a1a1c71'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'change_trigger_configs',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=False),
        sa.Column('is_demo', sa.Boolean(), nullable=False),
        sa.Column('rules', sa.JSON(), nullable=False),
        sa.Column('exclusions', sa.JSON(), nullable=False),
        sa.Column('minimum_conditions', sa.JSON(), nullable=False),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('created_by', sa.Uuid(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['created_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('version'),
    )
    op.create_table(
        'production_change_events',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('client_event_id', sa.String(length=128), nullable=False),
        sa.Column('machine_id', sa.Uuid(), nullable=False),
        sa.Column('area_id', sa.Uuid(), nullable=False),
        sa.Column('part_id', sa.Uuid(), nullable=True),
        sa.Column('part_revision_id', sa.Uuid(), nullable=True),
        sa.Column('change_types', sa.JSON(), nullable=False),
        sa.Column('previous_mould', sa.String(length=128), nullable=True),
        sa.Column('new_mould', sa.String(length=128), nullable=True),
        sa.Column('previous_material', sa.String(length=128), nullable=True),
        sa.Column('new_material', sa.String(length=128), nullable=True),
        sa.Column('previous_operator', sa.String(length=128), nullable=True),
        sa.Column('new_operator', sa.String(length=128), nullable=True),
        sa.Column('previous_shift', sa.String(length=64), nullable=True),
        sa.Column('new_shift', sa.String(length=64), nullable=True),
        sa.Column('operator_name', sa.String(length=128), nullable=True),
        sa.Column('shift_name', sa.String(length=64), nullable=True),
        sa.Column('reason', sa.Text(), nullable=True),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('changed_by', sa.Uuid(), nullable=False),
        sa.Column('occurred_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('fpa_required', sa.Boolean(), nullable=False),
        sa.Column('evaluation', sa.JSON(), nullable=False),
        sa.Column('config_version', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['area_id'], ['production_areas.id']),
        sa.ForeignKeyConstraint(['changed_by'], ['users.id']),
        sa.ForeignKeyConstraint(['machine_id'], ['machines.id']),
        sa.ForeignKeyConstraint(['part_id'], ['parts.id']),
        sa.ForeignKeyConstraint(['part_revision_id'], ['part_revisions.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('client_event_id', name='uq_change_event_client_id'),
    )
    op.create_index('ix_change_event_machine_occurred',
                    'production_change_events', ['machine_id', 'occurred_at'])
    op.create_index('ix_change_event_changed_by',
                    'production_change_events', ['changed_by', 'created_at'])
    op.create_table(
        'fpa_requirements',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('change_event_id', sa.Uuid(), nullable=False),
        sa.Column('machine_id', sa.Uuid(), nullable=False),
        sa.Column('area_id', sa.Uuid(), nullable=False),
        sa.Column('part_id', sa.Uuid(), nullable=True),
        sa.Column('part_revision_id', sa.Uuid(), nullable=True),
        sa.Column('status', sa.Enum('PENDING', 'CONFIRMED', 'FULFILLED', 'WAIVED',
                                    name='fpa_requirement_status'), nullable=False),
        sa.Column('reasons', sa.JSON(), nullable=False),
        sa.Column('config_version', sa.Integer(), nullable=True),
        sa.Column('linked_inspection_id', sa.Uuid(), nullable=True),
        sa.Column('fulfilled_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('fulfilled_by', sa.Uuid(), nullable=True),
        sa.Column('reviewed_by', sa.Uuid(), nullable=True),
        sa.Column('reviewed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('review_action', sa.String(length=32), nullable=True),
        sa.Column('review_remarks', sa.Text(), nullable=True),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['area_id'], ['production_areas.id']),
        sa.ForeignKeyConstraint(['change_event_id'], ['production_change_events.id']),
        sa.ForeignKeyConstraint(['fulfilled_by'], ['users.id']),
        sa.ForeignKeyConstraint(['linked_inspection_id'], ['inspections.id']),
        sa.ForeignKeyConstraint(['machine_id'], ['machines.id']),
        sa.ForeignKeyConstraint(['part_id'], ['parts.id']),
        sa.ForeignKeyConstraint(['part_revision_id'], ['part_revisions.id']),
        sa.ForeignKeyConstraint(['reviewed_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('change_event_id', name='uq_fpa_req_change_event'),
    )
    op.create_index('ix_fpa_req_status_machine', 'fpa_requirements',
                    ['status', 'machine_id'])
    op.create_index('ix_fpa_req_machine_part_status', 'fpa_requirements',
                    ['machine_id', 'part_id', 'status'])


def downgrade():
    # Drops only the three tables created above (feature rollback); no
    # pre-existing data is touched.
    op.drop_index('ix_fpa_req_machine_part_status', table_name='fpa_requirements')
    op.drop_index('ix_fpa_req_status_machine', table_name='fpa_requirements')
    op.drop_table('fpa_requirements')
    op.drop_index('ix_change_event_changed_by', table_name='production_change_events')
    op.drop_index('ix_change_event_machine_occurred', table_name='production_change_events')
    op.drop_table('production_change_events')
    op.drop_table('change_trigger_configs')
