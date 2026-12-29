"""Phase 4: Patrol (2-hourly) + Changeover Clearance.

Additive only: patrol_configs + machine_running_states +
patrol_schedules (UNIQUE machine_id+window_start) +
patrol_notification_outbox (UNIQUE dedupe_key, durable restart-safe
scheduler outbox) + patrol_sync_state (DB lazy-sync throttle) +
changeover_clearances (CO-YYYY-XXXX) + changeover_photos.
inspections.inspection_kind already exists (Phase 1). Permissions
are seeded idempotently by app.seed, not by this migration.

Revision ID: f9a0b1c2d3e4
Revises: e8f9a0b1c2d3
"""
from alembic import op
import sqlalchemy as sa

revision = "f9a0b1c2d3e4"
down_revision = "e8f9a0b1c2d3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "patrol_configs",
        sa.Column('id', sa.Uuid(), primary_key=True, nullable=False),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=False),
        sa.Column('is_demo', sa.Boolean(), nullable=False),
        sa.Column('interval_minutes', sa.Integer(), nullable=False),
        sa.Column('grace_minutes', sa.Integer(), nullable=False),
        sa.Column('reminder_before_minutes', sa.Integer(), nullable=False),
        sa.Column('shifts_json', sa.JSON(), nullable=False),
        sa.Column('enabled_area_ids', sa.JSON(), nullable=False),
        sa.Column('excluded_machine_ids', sa.JSON(), nullable=False),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('created_by', sa.Uuid(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('version'),
        sa.ForeignKeyConstraint(['created_by'], ['users.id']),
    )
    op.create_table(
        "machine_running_states",
        sa.Column('id', sa.Uuid(), primary_key=True, nullable=False),
        sa.Column('machine_id', sa.Uuid(), nullable=False),
        sa.Column('status', sa.Enum('RUNNING', 'IDLE', 'OFF', 'MAINTENANCE', name='machine_running_status'), nullable=False),
        sa.Column('running_since', sa.DateTime(timezone=True), nullable=True),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('updated_by', sa.Uuid(), nullable=True),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['machine_id'], ['machines.id']),
        sa.ForeignKeyConstraint(['updated_by'], ['users.id']),
        sa.UniqueConstraint('machine_id', name='uq_machine_running_state'),
    )
    op.create_index('ix_machine_running_status', "machine_running_states", ['status'], unique=False)
    op.create_table(
        "patrol_schedules",
        sa.Column('id', sa.Uuid(), primary_key=True, nullable=False),
        sa.Column('machine_id', sa.Uuid(), nullable=False),
        sa.Column('area_id', sa.Uuid(), nullable=False),
        sa.Column('shift_name', sa.String(length=64), nullable=False),
        sa.Column('window_start', sa.DateTime(timezone=True), nullable=False),
        sa.Column('window_end', sa.DateTime(timezone=True), nullable=False),
        sa.Column('grace_end', sa.DateTime(timezone=True), nullable=False),
        sa.Column('status', sa.Enum('UPCOMING', 'DUE', 'IN_PROGRESS', 'COMPLETED_OK', 'COMPLETED_NG', 'MISSED', 'SKIPPED', name='patrol_slot_status'), nullable=False),
        sa.Column('inspection_id', sa.Uuid(), nullable=True),
        sa.Column('started_by', sa.Uuid(), nullable=True),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('skip_reason', sa.Text(), nullable=True),
        sa.Column('skipped_by', sa.Uuid(), nullable=True),
        sa.Column('skipped_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('reminded_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('missed_alerted_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('config_version', sa.Integer(), nullable=True),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['area_id'], ['production_areas.id']),
        sa.ForeignKeyConstraint(['skipped_by'], ['users.id']),
        sa.ForeignKeyConstraint(['inspection_id'], ['inspections.id']),
        sa.UniqueConstraint('machine_id', 'window_start', name='uq_patrol_machine_window'),
        sa.ForeignKeyConstraint(['started_by'], ['users.id']),
        sa.ForeignKeyConstraint(['machine_id'], ['machines.id']),
    )
    op.create_index('ix_patrol_machine_status', "patrol_schedules", ['machine_id', 'status'], unique=False)
    op.create_index('ix_patrol_inspection', "patrol_schedules", ['inspection_id'], unique=False)
    op.create_index('ix_patrol_area_window', "patrol_schedules", ['area_id', 'window_start'], unique=False)
    op.create_index('ix_patrol_status_window', "patrol_schedules", ['status', 'window_start'], unique=False)
    op.create_table(
        "patrol_notification_outbox",
        sa.Column('id', sa.Uuid(), primary_key=True, nullable=False),
        sa.Column('dedupe_key', sa.String(length=255), nullable=False),
        sa.Column('slot_id', sa.Uuid(), nullable=False),
        sa.Column('kind', sa.Enum('DUE', 'REMINDER', 'MISSED', name='patrol_outbox_kind'), nullable=False),
        sa.Column('target_role', sa.String(length=32), nullable=False),
        sa.Column('title', sa.String(length=255), nullable=False),
        sa.Column('body', sa.Text(), nullable=False),
        sa.Column('status', sa.Enum('PENDING', 'SENT', 'FAILED', name='patrol_outbox_status'), nullable=False),
        sa.Column('attempts', sa.Integer(), nullable=False),
        sa.Column('last_error', sa.Text(), nullable=True),
        sa.Column('sent_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('dedupe_key', name='uq_patrol_outbox_dedupe'),
        sa.ForeignKeyConstraint(['slot_id'], ['patrol_schedules.id']),
    )
    op.create_index('ix_patrol_outbox_slot', "patrol_notification_outbox", ['slot_id'], unique=False)
    op.create_index('ix_patrol_outbox_status', "patrol_notification_outbox", ['status', 'created_at'], unique=False)
    op.create_table(
        "patrol_sync_state",
        sa.Column('id', sa.Integer(), primary_key=True, nullable=False),
        sa.Column('last_sync_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('last_sync_source', sa.String(length=32), nullable=True),
        sa.CheckConstraint('id = 1', name='ck_patrol_sync_singleton'),
    )
    op.create_table(
        "changeover_clearances",
        sa.Column('id', sa.Uuid(), primary_key=True, nullable=False),
        sa.Column('clearance_number', sa.String(length=32), nullable=False),
        sa.Column('client_event_id', sa.String(length=128), nullable=False),
        sa.Column('machine_id', sa.Uuid(), nullable=False),
        sa.Column('area_id', sa.Uuid(), nullable=False),
        sa.Column('from_part_id', sa.Uuid(), nullable=True),
        sa.Column('from_part_rev_id', sa.Uuid(), nullable=True),
        sa.Column('to_part_id', sa.Uuid(), nullable=False),
        sa.Column('to_part_rev_id', sa.Uuid(), nullable=False),
        sa.Column('change_event_id', sa.Uuid(), nullable=True),
        sa.Column('fpa_requirement_id', sa.Uuid(), nullable=True),
        sa.Column('linked_fpa_id', sa.Uuid(), nullable=True),
        sa.Column('status', sa.Enum('DRAFT', 'LINE_CLEARED', 'SETUP_VERIFIED', 'CLEARED', 'BLOCKED', 'CANCELLED', name='changeover_status'), nullable=False),
        sa.Column('old_stock_removed', sa.Boolean(), nullable=False),
        sa.Column('bins_labels_purged', sa.Boolean(), nullable=False),
        sa.Column('mould_tool_verified', sa.Boolean(), nullable=False),
        sa.Column('material_verified', sa.Boolean(), nullable=False),
        sa.Column('poka_yoke_checked', sa.Boolean(), nullable=False),
        sa.Column('checks_remarks', sa.Text(), nullable=True),
        sa.Column('scanned_new_barcode', sa.String(length=128), nullable=True),
        sa.Column('barcode_match_ok', sa.Boolean(), nullable=False),
        sa.Column('barcode_verified_by', sa.Uuid(), nullable=True),
        sa.Column('barcode_verified_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('requested_by', sa.Uuid(), nullable=False),
        sa.Column('verified_by', sa.Uuid(), nullable=True),
        sa.Column('verified_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('clear_remarks', sa.Text(), nullable=True),
        sa.Column('blocked_by', sa.Uuid(), nullable=True),
        sa.Column('blocked_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('block_reason', sa.Text(), nullable=True),
        sa.Column('cancelled_by', sa.Uuid(), nullable=True),
        sa.Column('cancelled_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('cancel_reason', sa.Text(), nullable=True),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['area_id'], ['production_areas.id']),
        sa.ForeignKeyConstraint(['requested_by'], ['users.id']),
        sa.CheckConstraint('from_part_id IS NULL OR from_part_id <> to_part_id OR from_part_rev_id IS NULL OR to_part_rev_id IS NULL OR from_part_rev_id <> to_part_rev_id', name='ck_changeover_from_to_differ'),
        sa.UniqueConstraint('client_event_id', name='uq_changeover_client_event'),
        sa.ForeignKeyConstraint(['from_part_id'], ['parts.id']),
        sa.ForeignKeyConstraint(['verified_by'], ['users.id']),
        sa.CheckConstraint('verified_by IS NULL OR verified_by <> requested_by', name='ck_changeover_four_eyes'),
        sa.ForeignKeyConstraint(['blocked_by'], ['users.id']),
        sa.ForeignKeyConstraint(['from_part_rev_id'], ['part_revisions.id']),
        sa.ForeignKeyConstraint(['cancelled_by'], ['users.id']),
        sa.ForeignKeyConstraint(['to_part_id'], ['parts.id']),
        sa.ForeignKeyConstraint(['to_part_rev_id'], ['part_revisions.id']),
        sa.ForeignKeyConstraint(['change_event_id'], ['production_change_events.id']),
        sa.ForeignKeyConstraint(['machine_id'], ['machines.id']),
        sa.ForeignKeyConstraint(['fpa_requirement_id'], ['fpa_requirements.id']),
        sa.UniqueConstraint('clearance_number', name='uq_changeover_number'),
        sa.ForeignKeyConstraint(['linked_fpa_id'], ['inspections.id']),
        sa.ForeignKeyConstraint(['barcode_verified_by'], ['users.id']),
    )
    op.create_index('ix_changeover_machine_status', "changeover_clearances", ['machine_id', 'status'], unique=False)
    op.create_index('ix_changeover_barcode', "changeover_clearances", ['scanned_new_barcode'], unique=False)
    op.create_index('ix_changeover_status_created', "changeover_clearances", ['status', 'created_at'], unique=False)
    op.create_table(
        "changeover_photos",
        sa.Column('id', sa.Uuid(), primary_key=True, nullable=False),
        sa.Column('changeover_id', sa.Uuid(), nullable=False),
        sa.Column('photo_kind', sa.Enum('EMPTY_LINE', 'NEW_LABEL', 'TOOL_SETUP', name='changeover_photo_kind'), nullable=False),
        sa.Column('object_key', sa.String(length=512), nullable=False),
        sa.Column('content_type', sa.String(length=64), nullable=False),
        sa.Column('size_bytes', sa.Integer(), nullable=False),
        sa.Column('sha256', sa.String(length=64), nullable=True),
        sa.Column('uploaded_by', sa.Uuid(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint('size_bytes >= 0 AND size_bytes <= 10485760', name='ck_changeover_photo_size'),
        sa.ForeignKeyConstraint(['changeover_id'], ['changeover_clearances.id']),
        sa.ForeignKeyConstraint(['uploaded_by'], ['users.id']),
        sa.UniqueConstraint('object_key'),
    )
    op.create_index('ix_changeover_photo_co_kind', "changeover_photos", ['changeover_id', 'photo_kind'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_changeover_photo_co_kind', table_name="changeover_photos")
    op.drop_table("changeover_photos")
    op.drop_index('ix_changeover_machine_status', table_name="changeover_clearances")
    op.drop_index('ix_changeover_barcode', table_name="changeover_clearances")
    op.drop_index('ix_changeover_status_created', table_name="changeover_clearances")
    op.drop_table("changeover_clearances")
    op.drop_table("patrol_sync_state")
    op.drop_index('ix_patrol_outbox_slot', table_name="patrol_notification_outbox")
    op.drop_index('ix_patrol_outbox_status', table_name="patrol_notification_outbox")
    op.drop_table("patrol_notification_outbox")
    op.drop_index('ix_patrol_machine_status', table_name="patrol_schedules")
    op.drop_index('ix_patrol_inspection', table_name="patrol_schedules")
    op.drop_index('ix_patrol_area_window', table_name="patrol_schedules")
    op.drop_index('ix_patrol_status_window', table_name="patrol_schedules")
    op.drop_table("patrol_schedules")
    op.drop_index('ix_machine_running_status', table_name="machine_running_states")
    op.drop_table("machine_running_states")
    op.drop_table("patrol_configs")
