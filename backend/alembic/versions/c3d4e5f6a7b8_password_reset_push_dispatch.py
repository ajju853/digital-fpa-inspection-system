"""password reset tokens, push dispatch log, token_version (FPA-QA-016)

Revision ID: c3d4e5f6a7b8
Revises: f7a1c2d3e4b5

- users.token_version: access-token revocation counter (JWT `tv` claim).
- password_reset_tokens: single-use expiring reset tokens (hash only).
- push_devices.is_active: unregister without deleting history.
- push_dispatch_log: one row per push dispatch attempt (sandbox
  recording until real FCM/APNs credentials exist).
"""
import sqlalchemy as sa
from alembic import op

revision = 'c3d4e5f6a7b8'
down_revision = 'f7a1c2d3e4b5'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('users') as batch:
        batch.add_column(sa.Column(
            'token_version', sa.Integer(), nullable=False, server_default='0'))
    with op.batch_alter_table('push_devices') as batch:
        batch.add_column(sa.Column(
            'is_active', sa.Boolean(), nullable=False, server_default=sa.true()))
    op.create_table(
        'password_reset_tokens',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('user_id', sa.Uuid(), nullable=False),
        sa.Column('token_hash', sa.String(length=64), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('used_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('requested_ip', sa.String(length=64), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('token_hash'),
    )
    op.create_index('ix_password_reset_tokens_token_hash',
                    'password_reset_tokens', ['token_hash'])
    op.create_index('ix_password_reset_tokens_user_id',
                    'password_reset_tokens', ['user_id'])
    op.create_index('ix_pwreset_user_created', 'password_reset_tokens',
                    ['user_id', 'created_at'])
    op.create_table(
        'push_dispatch_log',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('notification_id', sa.Uuid(), nullable=False),
        sa.Column('user_id', sa.Uuid(), nullable=False),
        sa.Column('device_id', sa.String(length=128), nullable=False),
        sa.Column('platform', sa.String(length=16), nullable=True),
        sa.Column('provider', sa.String(length=16), nullable=False),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('detail', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['notification_id'], ['notifications.id'],
                                ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_pushdispatch_notif', 'push_dispatch_log',
                    ['notification_id'])
    op.create_index('ix_pushdispatch_user_created', 'push_dispatch_log',
                    ['user_id', 'created_at'])


def downgrade():
    op.drop_index('ix_pushdispatch_user_created', table_name='push_dispatch_log')
    op.drop_index('ix_pushdispatch_notif', table_name='push_dispatch_log')
    op.drop_table('push_dispatch_log')
    op.drop_index('ix_pwreset_user_created', table_name='password_reset_tokens')
    op.drop_index('ix_password_reset_tokens_user_id',
                  table_name='password_reset_tokens')
    op.drop_index('ix_password_reset_tokens_token_hash',
                  table_name='password_reset_tokens')
    op.drop_table('password_reset_tokens')
    with op.batch_alter_table('push_devices') as batch:
        batch.drop_column('is_active')
    with op.batch_alter_table('users') as batch:
        batch.drop_column('token_version')
