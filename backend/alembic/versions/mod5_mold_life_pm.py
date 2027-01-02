"""Module 5: Mold Life & Shot-Count PM tables + molds:* permissions.

Revision ID: mod5_mold_life_pm
Revises: mod4_complaints_debit

Creates molds / mold_machine_assignments / mold_shot_logs /
mold_pm_records, seeds molds:read/log_shots/manage grants, and widens
the ai_documents source_type check to allow MOLD_PM (extractor
allowlist). total_shots is NULLABLE: NULL = UNINITIALIZED/No Data,
never a fake 0. Full downgrade drops only these objects and restores
the previous AI check constraint. SQLite + PostgreSQL.
"""
import uuid
from datetime import datetime, timezone

from alembic import op
import sqlalchemy as sa

revision = 'mod5_mold_life_pm'
down_revision = 'mod4_complaints_debit'
branch_labels = None
depends_on = None

_AI_OLD = ("source_type IN ('TEMPLATE','GOLDEN','GAUGE','INSPECTION',"
           "'NCR','SCAR','GRN','SOP')")
_AI_NEW = ("source_type IN ('TEMPLATE','GOLDEN','GAUGE','INSPECTION',"
           "'NCR','SCAR','GRN','SOP','MOLD_PM')")


def _swap_ai_check(new_sql):
    bind = op.get_bind()
    if not sa.inspect(bind).has_table('ai_documents'):
        return
    with op.batch_alter_table('ai_documents') as batch:
        batch.drop_constraint('ck_ai_doc_source_type', type_='check')
        batch.create_check_constraint('ck_ai_doc_source_type', new_sql)


def upgrade() -> None:
    op.create_table(
        'molds',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('mold_code', sa.String(length=64), nullable=False),
        sa.Column('name', sa.String(length=255), nullable=True),
        sa.Column('part_id', sa.Uuid(), nullable=True),
        sa.Column('cavity_count', sa.Integer(), nullable=False),
        sa.Column('pm_interval_shots', sa.BigInteger(), nullable=True),
        sa.Column('rated_life_shots', sa.BigInteger(), nullable=True),
        sa.Column('total_shots', sa.BigInteger(), nullable=True),
        sa.Column('shots_since_pm', sa.BigInteger(), nullable=True),
        sa.Column('pm_lock_mode', sa.String(length=8),
                  server_default='WARN', nullable=False),
        sa.Column('status', sa.String(length=16),
                  server_default='ACTIVE', nullable=False),
        sa.Column('is_demo', sa.Boolean(), server_default='0',
                  nullable=False),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('created_by', sa.Uuid(), nullable=True),
        sa.Column('updated_by', sa.Uuid(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint('cavity_count > 0', name='ck_mold_cavity'),
        sa.CheckConstraint(
            'pm_interval_shots IS NULL OR pm_interval_shots > 0',
            name='ck_mold_pm_interval'),
        sa.CheckConstraint(
            'rated_life_shots IS NULL OR rated_life_shots > 0',
            name='ck_mold_rated_life'),
        sa.CheckConstraint('total_shots IS NULL OR total_shots >= 0',
                           name='ck_mold_total_shots'),
        sa.CheckConstraint(
            'shots_since_pm IS NULL OR shots_since_pm >= 0',
            name='ck_mold_shots_since_pm'),
        sa.CheckConstraint("pm_lock_mode IN ('WARN','BLOCK')",
                           name='ck_mold_lock_mode'),
        sa.CheckConstraint(
            "status IN ('ACTIVE','PM_DUE','IN_PM','RETIRED')",
            name='ck_mold_status'),
        sa.ForeignKeyConstraint(['part_id'], ['parts.id']),
        sa.ForeignKeyConstraint(['created_by'], ['users.id']),
        sa.ForeignKeyConstraint(['updated_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('mold_code', name='uq_molds_mold_code'),
    )
    op.create_index('ix_molds_code', 'molds', ['mold_code'])
    op.create_index('ix_molds_status', 'molds', ['status'])
    op.create_index('ix_molds_part', 'molds', ['part_id'])

    op.create_table(
        'mold_machine_assignments',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('mold_id', sa.Uuid(), nullable=False),
        sa.Column('machine_id', sa.Uuid(), nullable=False),
        sa.Column('mounted_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('unmounted_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('assigned_by', sa.Uuid(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['mold_id'], ['molds.id']),
        sa.ForeignKeyConstraint(['machine_id'], ['machines.id']),
        sa.ForeignKeyConstraint(['assigned_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_mold_assign_mold_open', 'mold_machine_assignments',
                    ['mold_id', 'unmounted_at'])
    op.create_index('ix_mold_assign_machine_open',
                    'mold_machine_assignments',
                    ['machine_id', 'unmounted_at'])

    op.create_table(
        'mold_shot_logs',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('mold_id', sa.Uuid(), nullable=False),
        sa.Column('machine_id', sa.Uuid(), nullable=True),
        sa.Column('shift_date', sa.Date(), nullable=False),
        sa.Column('shift_code', sa.String(length=16), nullable=False),
        sa.Column('delta_shots', sa.BigInteger(), nullable=False),
        sa.Column('source', sa.String(length=16), nullable=False),
        sa.Column('client_event_id', sa.String(length=128), nullable=False),
        sa.Column('observation_tag', sa.String(length=16), nullable=True),
        sa.Column('photo_storage_key', sa.String(length=512), nullable=True),
        sa.Column('logged_by', sa.Uuid(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint('delta_shots > 0', name='ck_mold_shot_delta'),
        sa.CheckConstraint(
            "source IN ('MANUAL_SHIFT','CSV_IMPORT','PLC_WEBHOOK')",
            name='ck_mold_shot_source'),
        sa.CheckConstraint(
            "observation_tag IS NULL OR observation_tag IN "
            "('VENTING','FLASH','OK')", name='ck_mold_shot_tag'),
        sa.ForeignKeyConstraint(['mold_id'], ['molds.id']),
        sa.ForeignKeyConstraint(['machine_id'], ['machines.id']),
        sa.ForeignKeyConstraint(['logged_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('client_event_id',
                            name='uq_mold_shot_client_event'),
    )
    op.create_index('ix_mold_shot_mold_date', 'mold_shot_logs',
                    ['mold_id', 'shift_date'])
    op.create_index('ix_mold_shot_machine_date', 'mold_shot_logs',
                    ['machine_id', 'shift_date'])

    op.create_table(
        'mold_pm_records',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('mold_id', sa.Uuid(), nullable=False),
        sa.Column('pm_type', sa.String(length=16), nullable=False),
        sa.Column('shots_at_pm', sa.BigInteger(), nullable=True),
        sa.Column('checklist_json', sa.JSON(), nullable=True),
        sa.Column('report_storage_key', sa.String(length=512), nullable=True),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('performed_by', sa.Uuid(), nullable=True),
        sa.Column('verified_by', sa.Uuid(), nullable=True),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('verified_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "pm_type IN ('CLEANING','VENTING','REPAIR','OVERHAUL')",
            name='ck_mold_pm_type'),
        sa.CheckConstraint('shots_at_pm IS NULL OR shots_at_pm >= 0',
                           name='ck_mold_pm_shots'),
        sa.ForeignKeyConstraint(['mold_id'], ['molds.id']),
        sa.ForeignKeyConstraint(['performed_by'], ['users.id']),
        sa.ForeignKeyConstraint(['verified_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_mold_pm_mold', 'mold_pm_records',
                    ['mold_id', 'created_at'])

    _swap_ai_check(_AI_NEW)
    _seed_permissions()


def _seed_permissions() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table('permissions') or \
            not inspector.has_table('roles'):
        return
    now = datetime.now(timezone.utc).isoformat()

    def _uuid_param(value):
        return value.hex if bind.dialect.name == 'sqlite' else str(value)

    grants = {
        'molds:read': ('INSPECTOR', 'QUALITY_ENGINEER',
                       'QUALITY_MANAGER', 'ADMINISTRATOR'),
        'molds:log_shots': ('INSPECTOR', 'QUALITY_ENGINEER',
                            'QUALITY_MANAGER'),
        'molds:manage': ('QUALITY_ENGINEER', 'QUALITY_MANAGER',
                         'ADMINISTRATOR'),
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
        for code in ('molds:read', 'molds:log_shots', 'molds:manage'):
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
    _swap_ai_check(_AI_OLD)
    op.drop_index('ix_mold_pm_mold', table_name='mold_pm_records')
    op.drop_table('mold_pm_records')
    op.drop_index('ix_mold_shot_machine_date', table_name='mold_shot_logs')
    op.drop_index('ix_mold_shot_mold_date', table_name='mold_shot_logs')
    op.drop_table('mold_shot_logs')
    op.drop_index('ix_mold_assign_machine_open',
                  table_name='mold_machine_assignments')
    op.drop_index('ix_mold_assign_mold_open',
                  table_name='mold_machine_assignments')
    op.drop_table('mold_machine_assignments')
    op.drop_index('ix_molds_part', table_name='molds')
    op.drop_index('ix_molds_status', table_name='molds')
    op.drop_index('ix_molds_code', table_name='molds')
    op.drop_table('molds')
