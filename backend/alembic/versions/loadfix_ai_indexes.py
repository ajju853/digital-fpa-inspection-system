"""Load-test fix indexes: AI retrieval ordering + fastpath counts.

- ix_ai_doc_current_source_updated on
  ai_documents(is_current, source_type, updated_at): retriever
  filters is_current + source_type and orders by updated_at DESC
  per source type before the candidate cap, and the corpus
  fingerprint takes count/max(updated_at) over current docs. The
  existing ix_ai_doc_current_source (is_current, source_type)
  cannot serve the ordering/max, so both sorted/scanned.
- ix_insp_kind_status on inspections(inspection_kind, status):
  fastpath inspection-list counts filter inspection_kind='FPA'
  GROUP BY status (and shift-brief counts kind+status). Existing
  ix_insp_kind_id / ix_insp_status_created do not cover the pair.

SQLite + PostgreSQL compatible (plain b-tree indexes, no partial/
expression index). Idempotent-ish: each index is created only if
its name is absent, so a re-run / a DB where an operator already
added it by hand does not fail. Downgrade drops only if present.

NOTE for the coordinator: down_revision is e7f8a9b0c1d2 (the head
when this was written). Another load-fix agent may also add a
migration off the same head; chain the two (repoint one
down_revision) before merging so there is a single head.
"""
import sqlalchemy as sa
from alembic import op

revision = "loadfix_ai_indexes"
down_revision = "e7f8a9b0c1d2"
branch_labels = None
depends_on = None

_INDEXES = (
    ("ix_ai_doc_current_source_updated", "ai_documents",
     ["is_current", "source_type", "updated_at"]),
    ("ix_insp_kind_status", "inspections",
     ["inspection_kind", "status"]),
)


def _existing_index_names(bind, table):
    inspector = sa.inspect(bind)
    if table not in inspector.get_table_names():
        return None  # table absent: nothing to index
    return {ix["name"] for ix in inspector.get_indexes(table)}


def upgrade():
    bind = op.get_bind()
    for name, table, columns in _INDEXES:
        existing = _existing_index_names(bind, table)
        if existing is None or name in existing:
            continue
        op.create_index(name, table, columns, unique=False)


def downgrade():
    bind = op.get_bind()
    for name, table, _columns in reversed(_INDEXES):
        existing = _existing_index_names(bind, table)
        if existing is None or name not in existing:
            continue
        op.drop_index(name, table_name=table)
