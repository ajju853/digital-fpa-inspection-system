"""merge import-unique head with feature-merge head into one

Revision ID: f7a1c2d3e4b5
Revises: b7c4d9a21f03, e5f6a7b8c9d0

b7c4d9a21f03 (partial unique index on committed import jobs) branched
from 7900043d10a1 after e5f6a7b8c9d0 had already merged the six
feature heads, leaving two heads. With two heads `alembic upgrade
head` fails outright ("Multiple head revisions are present"), which
breaks the Docker/CI deploy path and the startup schema check. This
merge revision joins them; it changes no schema (the two branches
touch disjoint objects).
"""
revision = 'f7a1c2d3e4b5'
down_revision = ('b7c4d9a21f03', 'e5f6a7b8c9d0')
branch_labels = None
depends_on = None


def upgrade():
    pass


def downgrade():
    pass
