"""AI observability metrics on ai_interactions.

Revision ID: d6e7f8a9b0c1
Revises: c5d6e7f8a9b0

Additive nullable/defaulted columns: TTFT, retrieval latency,
retrieved count, exact-cache hit, prompt version. No raw query
or answer text is stored (existing privacy contract unchanged).
"""
from alembic import op
import sqlalchemy as sa

revision = 'd6e7f8a9b0c1'
down_revision = 'c5d6e7f8a9b0'
branch_labels = None
depends_on = None

_COLUMNS = (
    ('ttft_ms', sa.Integer(), None),
    ('retrieval_ms', sa.Integer(), None),
    ('retrieved_count', sa.Integer(), '0'),
    ('cache_hit', sa.Boolean(), '0'),
    ('prompt_version', sa.String(length=32), None),
)


def upgrade():
    with op.batch_alter_table('ai_interactions') as batch:
        for name, type_, default in _COLUMNS:
            batch.add_column(sa.Column(
                name, type_, nullable=default is None,
                server_default=default))


def downgrade():
    with op.batch_alter_table('ai_interactions') as batch:
        for name, _type, _default in reversed(_COLUMNS):
            batch.drop_column(name)
