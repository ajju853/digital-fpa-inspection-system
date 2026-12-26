"""gauge calibration tracker tables + gauges permissions

Revision ID: 7ea2a7af84a6
Revises: 85e88a1a1c71

Based on the latest committed head (85e88a1a1c71). Other in-flight
migrations also revise 85e88a1a1c71 (bulk import 7900043d10a1,
dashboard indexes cc30141910fa, golden sample 9f3c1a7b2d4e, i18n
f1a2b3c4d5e6, change trigger a1f9c2d4e6b7); they touch disjoint
objects, so when they land together Alembic will report multiple
heads and a trivial merge revision will be needed.

Non-destructive: creates gauges / gauge_calibration_records /
gauge_usages and inserts the gauges:read / gauges:manage permissions
with role grants (read: all roles; manage: QUALITY_MANAGER +
ADMINISTRATOR) so existing databases gain the feature without a
re-seed. Downgrade drops only these tables/permissions.
"""
import uuid
from datetime import datetime, timezone

from alembic import op
import sqlalchemy as sa

revision = '7ea2a7af84a6'
down_revision = '85e88a1a1c71'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'gauges',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('code', sa.String(length=64), nullable=False),
        sa.Column('name', sa.String(length=255), nullable=False),
        sa.Column('gauge_type', sa.String(length=128), nullable=False),
        sa.Column('serial_number', sa.String(length=128), nullable=True),
        sa.Column('range_min', sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column('range_max', sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column('range_unit', sa.String(length=32), nullable=True),
        sa.Column('resolution', sa.Numeric(precision=14, scale=6), nullable=True),
        sa.Column('resolution_unit', sa.String(length=32), nullable=True),
        sa.Column('certificate_number', sa.String(length=128), nullable=True),
        sa.Column('last_calibration_date', sa.Date(), nullable=True),
        sa.Column('calibration_due_date', sa.Date(), nullable=True),
        sa.Column('is_active', sa.Boolean(), nullable=False),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('created_by', sa.Uuid(), nullable=True),
        sa.Column('updated_by', sa.Uuid(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            'range_min IS NULL OR range_max IS NULL OR range_min <= range_max',
            name='ck_gauge_range'),
        sa.CheckConstraint('resolution IS NULL OR resolution > 0',
                           name='ck_gauge_resolution'),
        sa.CheckConstraint(
            'last_calibration_date IS NULL OR calibration_due_date IS NULL'
            ' OR calibration_due_date >= last_calibration_date',
            name='ck_gauge_cal_dates'),
        sa.ForeignKeyConstraint(['created_by'], ['users.id']),
        sa.ForeignKeyConstraint(['updated_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('code'),
        sa.UniqueConstraint('serial_number'),
    )
    op.create_index('ix_gauges_code', 'gauges', ['code'])
    op.create_index('ix_gauges_calibration_due_date', 'gauges',
                    ['calibration_due_date'])
    op.create_index('ix_gauges_active_due', 'gauges',
                    ['is_active', 'calibration_due_date'])
    op.create_index('ix_gauges_type_active', 'gauges',
                    ['gauge_type', 'is_active'])

    op.create_table(
        'gauge_calibration_records',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('gauge_id', sa.Uuid(), nullable=False),
        sa.Column('certificate_number', sa.String(length=128), nullable=False),
        sa.Column('calibration_date', sa.Date(), nullable=False),
        sa.Column('due_date', sa.Date(), nullable=False),
        sa.Column('calibrated_by', sa.String(length=255), nullable=True),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('certificate_object_key', sa.String(length=512), nullable=True),
        sa.Column('certificate_file_name', sa.String(length=255), nullable=True),
        sa.Column('certificate_content_type', sa.String(length=64), nullable=True),
        sa.Column('certificate_size_bytes', sa.BigInteger(), nullable=True),
        sa.Column('certificate_sha256', sa.String(length=64), nullable=True),
        sa.Column('recorded_by', sa.Uuid(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint('due_date >= calibration_date',
                           name='ck_gauge_cal_record_dates'),
        sa.ForeignKeyConstraint(['gauge_id'], ['gauges.id']),
        sa.ForeignKeyConstraint(['recorded_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('certificate_object_key'),
    )
    op.create_index('ix_gauge_calibration_records_gauge_id',
                    'gauge_calibration_records', ['gauge_id'])
    op.create_index('ix_gauge_cal_gauge_date', 'gauge_calibration_records',
                    ['gauge_id', 'calibration_date'])
    op.create_index('ix_gauge_cal_due', 'gauge_calibration_records',
                    ['due_date'])

    op.create_table(
        'gauge_usages',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('gauge_id', sa.Uuid(), nullable=False),
        sa.Column('inspection_id', sa.Uuid(), nullable=False),
        sa.Column('checkpoint_id', sa.Uuid(), nullable=False),
        sa.Column('inspection_checkpoint_id', sa.Uuid(), nullable=False),
        sa.Column('calibration_record_id', sa.Uuid(), nullable=True),
        sa.Column('measurement_value', sa.Numeric(precision=14, scale=4),
                  nullable=True),
        sa.Column('measurement_unit', sa.String(length=32), nullable=True),
        sa.Column('snapshot', sa.JSON(), nullable=False),
        sa.Column('used_by', sa.Uuid(), nullable=True),
        sa.Column('used_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['gauge_id'], ['gauges.id']),
        sa.ForeignKeyConstraint(['inspection_id'], ['inspections.id']),
        sa.ForeignKeyConstraint(['checkpoint_id'], ['checkpoints.id']),
        sa.ForeignKeyConstraint(['inspection_checkpoint_id'],
                                ['inspection_checkpoints.id']),
        sa.ForeignKeyConstraint(['calibration_record_id'],
                                ['gauge_calibration_records.id']),
        sa.ForeignKeyConstraint(['used_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('inspection_checkpoint_id',
                            name='uq_gauge_usage_insp_cp'),
    )
    op.create_index('ix_gauge_usage_gauge_used', 'gauge_usages',
                    ['gauge_id', 'used_at'])
    op.create_index('ix_gauge_usage_inspection', 'gauge_usages',
                    ['inspection_id'])

    _seed_permissions()


def _seed_permissions() -> None:
    """Insert gauges:* permissions + grants if the RBAC tables already
    hold seeded roles (existing DB). Fresh DBs get the same via seed.py;
    every insert is existence-checked so re-running is safe."""
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table('permissions') or \
            not inspector.has_table('roles'):
        return
    now = datetime.now(timezone.utc).isoformat()
    # Raw text inserts bypass the Uuid type: SQLite stores CHAR(32) hex,
    # Postgres accepts the dashed string form.
    def _uuid_param(value):
        return value.hex if bind.dialect.name == 'sqlite' else str(value)
    grants = {
        'gauges:read': ('INSPECTOR', 'QUALITY_ENGINEER',
                        'QUALITY_MANAGER', 'ADMINISTRATOR'),
        'gauges:manage': ('QUALITY_MANAGER', 'ADMINISTRATOR'),
    }
    for code, role_codes in grants.items():
        perm_id = bind.execute(
            sa.text('SELECT id FROM permissions WHERE code = :code'),
            {'code': code}).scalar()
        if perm_id is None:
            perm_id = uuid.uuid4()
            bind.execute(
                sa.text('INSERT INTO permissions '
                        '(id, code, description, created_at, updated_at) '
                        'VALUES (:id, :code, :code, :now, :now)'),
                {'id': _uuid_param(perm_id), 'code': code, 'now': now})
        for role_code in role_codes:
            role_id = bind.execute(
                sa.text('SELECT id FROM roles WHERE code = :code'),
                {'code': role_code}).scalar()
            if role_id is None:
                continue
            role_param = _uuid_param(role_id) if isinstance(
                role_id, uuid.UUID) else role_id
            perm_param = _uuid_param(perm_id) if isinstance(
                perm_id, uuid.UUID) else perm_id
            exists = bind.execute(
                sa.text('SELECT 1 FROM role_permissions '
                        'WHERE role_id = :r AND permission_id = :p'),
                {'r': role_param, 'p': perm_param}).scalar()
            if not exists:
                bind.execute(
                    sa.text('INSERT INTO role_permissions '
                            '(role_id, permission_id) VALUES (:r, :p)'),
                    {'r': role_param, 'p': perm_param})


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if inspector.has_table('permissions'):
        for code in ('gauges:read', 'gauges:manage'):
            perm_id = bind.execute(
                sa.text('SELECT id FROM permissions WHERE code = :code'),
                {'code': code}).scalar()
            if perm_id is not None:
                bind.execute(
                    sa.text('DELETE FROM role_permissions '
                            'WHERE permission_id = :p'), {'p': perm_id})
                bind.execute(
                    sa.text('DELETE FROM permissions WHERE id = :p'),
                    {'p': perm_id})
    op.drop_index('ix_gauge_usage_inspection', table_name='gauge_usages')
    op.drop_index('ix_gauge_usage_gauge_used', table_name='gauge_usages')
    op.drop_table('gauge_usages')
    op.drop_index('ix_gauge_cal_due', table_name='gauge_calibration_records')
    op.drop_index('ix_gauge_cal_gauge_date',
                  table_name='gauge_calibration_records')
    op.drop_index('ix_gauge_calibration_records_gauge_id',
                  table_name='gauge_calibration_records')
    op.drop_table('gauge_calibration_records')
    op.drop_index('ix_gauges_type_active', table_name='gauges')
    op.drop_index('ix_gauges_active_due', table_name='gauges')
    op.drop_index('ix_gauges_calibration_due_date', table_name='gauges')
    op.drop_index('ix_gauges_code', table_name='gauges')
    op.drop_table('gauges')
