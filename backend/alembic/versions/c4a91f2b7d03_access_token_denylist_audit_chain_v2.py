"""access-token jti denylist + audit chain v2 (FPA-QA-005/008)

Revision ID: c4a91f2b7d03
Revises: f7a1c2d3e4b5

- issued_access_tokens: registry of minted access-token jtis;
  revoked_at is the denylist checked in deps.get_current_user, so
  logout / password change kill live access tokens immediately
  instead of at expiry (FPA-QA-005).
- audit_logs.hash_version: 1 for existing rows (legacy hash content),
  2 for new rows (hash also covers created_at/actor_role/IP/
  correlation_id). The verifier dispatches per row, so history
  keeps verifying (FPA-QA-008).
- uq_audit_prev_hash unique index: one child per parent hash, so
  concurrent appends cannot fork the audit chain. If the existing
  table already contains forks (duplicate non-null prev_hash), the
  migration refuses with a clear error instead of silently picking
  a winner — a forked audit chain needs operator investigation.
"""
from alembic import op
import sqlalchemy as sa

revision = 'c4a91f2b7d03'
down_revision = 'f7a1c2d3e4b5'
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    forks = bind.execute(sa.text(
        "SELECT prev_hash, COUNT(*) AS n FROM audit_logs "
        "WHERE prev_hash IS NOT NULL "
        "GROUP BY prev_hash HAVING COUNT(*) > 1")).fetchall()
    if forks:
        raise RuntimeError(
            "audit_logs already contains forked hash-chain rows "
            f"({len(forks)} duplicated prev_hash value(s)); refusing "
            "to add uq_audit_prev_hash until an operator investigates "
            "the fork (see app/audit_verify.py). No schema changed.")
    op.create_table(
        'issued_access_tokens',
        sa.Column('jti', sa.String(length=64), primary_key=True),
        sa.Column('user_id', sa.Uuid(),
                  sa.ForeignKey('users.id', ondelete='CASCADE'),
                  nullable=False),
        sa.Column('family_id', sa.Uuid(), nullable=True),
        sa.Column('expires_at', sa.DateTime(timezone=True),
                  nullable=False),
        sa.Column('revoked_at', sa.DateTime(timezone=True),
                  nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True),
                  nullable=False))
    op.create_index('ix_issued_access_user', 'issued_access_tokens',
                    ['user_id'])
    op.create_index('ix_issued_access_family', 'issued_access_tokens',
                    ['family_id'])
    op.create_index('ix_issued_access_expires', 'issued_access_tokens',
                    ['expires_at'])
    op.add_column('audit_logs', sa.Column(
        'hash_version', sa.Integer(), nullable=False,
        server_default='1'))
    op.create_index('uq_audit_prev_hash', 'audit_logs', ['prev_hash'],
                    unique=True)


def downgrade():
    op.drop_index('uq_audit_prev_hash', table_name='audit_logs')
    op.drop_column('audit_logs', 'hash_version')
    op.drop_index('ix_issued_access_expires',
                  table_name='issued_access_tokens')
    op.drop_index('ix_issued_access_family',
                  table_name='issued_access_tokens')
    op.drop_index('ix_issued_access_user',
                  table_name='issued_access_tokens')
    op.drop_table('issued_access_tokens')
