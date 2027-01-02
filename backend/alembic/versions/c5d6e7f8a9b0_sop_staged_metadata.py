"""SOP Vault staged metadata on sop_versions (H1).

Revision ID: c5d6e7f8a9b0
Revises: b3c4d5e6f7a8

A pending upload previously mutated the live SopDocument
(title/category/machine/part/role_scope/is_active), so an
unapproved revision could widen access to the currently approved
revision. Uploads now stage routing metadata on the version row;
it is applied to SopDocument only in the QM approve transaction.
Additive nullable columns; pre-fix rows keep live-doc metadata.
"""
from alembic import op
import sqlalchemy as sa

revision = 'c5d6e7f8a9b0'
down_revision = 'b3c4d5e6f7a8'
branch_labels = None
depends_on = None

_COLUMNS = (
    ('staged_title', sa.String(length=512)),
    ('staged_category', sa.String(length=128)),
    ('staged_machine_id', sa.Uuid()),
    ('staged_part_id', sa.Uuid()),
    ('staged_role_scope', sa.String(length=255)),
)


def upgrade():
    with op.batch_alter_table('sop_versions') as batch:
        for name, type_ in _COLUMNS:
            batch.add_column(sa.Column(name, type_, nullable=True))
        batch.create_foreign_key(
            'fk_sop_versions_staged_machine', 'machines',
            ['staged_machine_id'], ['id'])
        batch.create_foreign_key(
            'fk_sop_versions_staged_part', 'parts',
            ['staged_part_id'], ['id'])


def downgrade():
    with op.batch_alter_table('sop_versions') as batch:
        batch.drop_constraint('fk_sop_versions_staged_part',
                              type_='foreignkey')
        batch.drop_constraint('fk_sop_versions_staged_machine',
                              type_='foreignkey')
        for name, _type in reversed(_COLUMNS):
            batch.drop_column(name)
