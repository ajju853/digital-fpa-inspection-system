"""merge password-reset and access-denylist migration heads

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8, c4a91f2b7d03

c3d4e5f6a7b8 (FPA-QA-016 password reset / push dispatch) and
c4a91f2b7d03 (FPA-QA-005/008 access-token denylist / audit chain v2)
both descend from f7a1c2d3e4b5 and touch disjoint objects. This merge
revision joins them so `alembic upgrade head` has a single head; it
changes no schema.
"""
revision = 'd4e5f6a7b8c9'
down_revision = ('c3d4e5f6a7b8', 'c4a91f2b7d03')
branch_labels = None
depends_on = None


def upgrade():
    pass


def downgrade():
    pass
