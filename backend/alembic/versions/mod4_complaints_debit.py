"""Module 4 — Customer Complaints & Debit Notes.

Additive: customer_complaints + debit_notes + debit_note_lines
(linked to existing parts / ncr_records / users), and the
ai_documents source-type CHECK is widened with CUSTOMER_COMPLAINT
+ DEBIT_NOTE. The CHECK rewrite is DYNAMIC (existing values are
read back and unioned) so Module 3's parallel additions to the
same constraint are never clobbered when the chain integrates.
Permissions are seeded idempotently by app.seed (permissions.py),
not by this migration. SQLite + PostgreSQL compatible.

Revision ID: mod4_complaints_debit
Revises: mod3_copq_cockpit
"""
import re

from alembic import op
import sqlalchemy as sa

revision = "mod4_complaints_debit"
down_revision = "mod3_copq_cockpit"
branch_labels = None
depends_on = None

_AI_NEW = ("CUSTOMER_COMPLAINT", "DEBIT_NOTE")
_AI_BASE = ("TEMPLATE", "GOLDEN", "GAUGE", "INSPECTION", "NCR",
            "SCAR", "GRN", "SOP")


def _ai_source_values(bind):
    """Current ck_ai_doc_source_type values, or the known base."""
    try:
        if bind.dialect.name == "postgresql":
            row = bind.execute(sa.text(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                "WHERE conname = 'ck_ai_doc_source_type'")).first()
            sql = row[0] if row else ""
        else:
            row = bind.execute(sa.text(
                "SELECT sql FROM sqlite_master WHERE type='table' "
                "AND name='ai_documents'")).first()
            sql = row[0] if row else ""
    except Exception:
        sql = ""
    values = re.findall(r"'([A-Z_]+)'", sql or "")
    # Keep only plausible source-type tokens (the IN list).
    values = [v for v in values if v.isupper() and len(v) >= 3]
    return tuple(dict.fromkeys(values)) or _AI_BASE


def _set_ai_check(values):
    bind = op.get_bind()
    if "ai_documents" not in sa.inspect(bind).get_table_names():
        return
    in_list = ",".join(f"'{v}'" for v in values)
    check = f"source_type IN ({in_list})"
    if bind.dialect.name == "postgresql":
        op.execute("ALTER TABLE ai_documents DROP CONSTRAINT "
                   "IF EXISTS ck_ai_doc_source_type")
        op.create_check_constraint(
            "ck_ai_doc_source_type", "ai_documents", check)
    else:
        with op.batch_alter_table("ai_documents") as batch:
            batch.drop_constraint("ck_ai_doc_source_type",
                                  type_="check")
            batch.create_check_constraint(
                "ck_ai_doc_source_type", check)


def upgrade() -> None:
    op.create_table(
        "customer_complaints",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("complaint_no", sa.String(32), nullable=False),
        sa.Column("customer_name", sa.String(255), nullable=False),
        sa.Column("part_id", sa.Uuid(), nullable=False),
        sa.Column("affected_lot_code", sa.String(128),
                  nullable=True),
        sa.Column("reported_qty", sa.Integer(), nullable=False),
        sa.Column("severity",
                  sa.Enum("LOW", "MED", "HIGH", "CRITICAL",
                          name="complaint_severity"),
                  nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("d3_due_at", sa.DateTime(timezone=True),
                  nullable=False),
        sa.Column("d4_due_at", sa.DateTime(timezone=True),
                  nullable=False),
        sa.Column("d6_due_at", sa.DateTime(timezone=True),
                  nullable=False),
        sa.Column("d8_due_at", sa.DateTime(timezone=True),
                  nullable=False),
        sa.Column("status",
                  sa.Enum("OPEN", "CONTAINED", "CAPA", "CLOSED",
                          name="complaint_status"),
                  nullable=False),
        sa.Column("ncr_id", sa.Uuid(), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("assigned_to", sa.Uuid(), nullable=True),
        sa.Column("evidence_files", sa.JSON(), nullable=False),
        sa.Column("closed_by", sa.Uuid(), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True),
                  nullable=True),
        sa.Column("closure_note", sa.Text(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  nullable=False),
        sa.CheckConstraint("reported_qty >= 0",
                           name="ck_complaint_reported_qty"),
        sa.ForeignKeyConstraint(["assigned_to"], ["users.id"]),
        sa.ForeignKeyConstraint(["closed_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["ncr_id"], ["ncr_records.id"]),
        sa.ForeignKeyConstraint(["part_id"], ["parts.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("complaint_no", name="uq_complaint_no"),
    )
    op.create_index("ix_complaint_status_created",
                    "customer_complaints", ["status", "created_at"])
    op.create_index("ix_complaint_customer", "customer_complaints",
                    ["customer_name"])
    op.create_index("ix_complaint_part_status",
                    "customer_complaints", ["part_id", "status"])
    op.create_index("ix_complaint_ncr", "customer_complaints",
                    ["ncr_id"])
    op.create_index("ix_complaint_assigned_status",
                    "customer_complaints",
                    ["assigned_to", "status"])

    op.create_table(
        "debit_notes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("dn_number", sa.String(32), nullable=False),
        sa.Column("complaint_id", sa.Uuid(), nullable=False),
        sa.Column("status",
                  sa.Enum("DRAFT", "REVIEW", "APPROVED", "REJECTED",
                          name="debit_note_status"),
                  nullable=False),
        sa.Column("currency", sa.String(3), server_default="INR",
                  nullable=False),
        sa.Column("subtotal_inr", sa.Numeric(14, 2),
                  nullable=False),
        sa.Column("tax_note", sa.String(512), nullable=True),
        sa.Column("total_inr", sa.Numeric(14, 2), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("approved_by", sa.Uuid(), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True),
                  nullable=True),
        sa.Column("rejected_by", sa.Uuid(), nullable=True),
        sa.Column("rejection_note", sa.Text(), nullable=True),
        sa.Column("erp_ref_no", sa.String(128), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  nullable=False),
        sa.CheckConstraint(
            "approved_by IS NULL OR approved_by <> created_by",
            name="ck_debit_note_four_eyes"),
        sa.CheckConstraint("currency = 'INR'",
                           name="ck_debit_note_currency"),
        sa.CheckConstraint("subtotal_inr >= 0 AND total_inr >= 0",
                           name="ck_debit_note_amounts"),
        sa.ForeignKeyConstraint(["approved_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["complaint_id"],
                                ["customer_complaints.id"]),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["rejected_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("dn_number",
                            name="uq_debit_note_number"),
    )
    op.create_index("ix_debit_complaint_status", "debit_notes",
                    ["complaint_id", "status"])
    op.create_index("ix_debit_status_created", "debit_notes",
                    ["status", "created_at"])

    op.create_table(
        "debit_note_lines",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("debit_note_id", sa.Uuid(), nullable=False),
        sa.Column("charge_type",
                  sa.Enum("SORTING", "FREIGHT", "REPLACEMENT",
                          "REWORK", "PENALTY",
                          name="debit_charge_type"),
                  nullable=False),
        sa.Column("description", sa.String(512), nullable=False),
        sa.Column("qty", sa.Numeric(14, 3), nullable=False),
        sa.Column("rate_inr", sa.Numeric(14, 2), nullable=False),
        sa.Column("amount_inr", sa.Numeric(14, 2), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  nullable=False),
        sa.CheckConstraint(
            "qty > 0 AND rate_inr >= 0 AND amount_inr >= 0",
            name="ck_debit_line_amounts"),
        sa.ForeignKeyConstraint(["debit_note_id"],
                                ["debit_notes.id"],
                                ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_debit_line_note", "debit_note_lines",
                    ["debit_note_id"])

    bind = op.get_bind()
    values = list(_ai_source_values(bind))
    for value in _AI_NEW:
        if value not in values:
            values.append(value)
    _set_ai_check(values)


def downgrade() -> None:
    bind = op.get_bind()
    values = [v for v in _ai_source_values(bind)
              if v not in _AI_NEW]
    # Rows of the removed source types would violate the restored
    # CHECK; archive-delete them first (index rows are rebuildable).
    if "ai_documents" in sa.inspect(bind).get_table_names():
        bind.execute(sa.text(
            "DELETE FROM ai_chunks WHERE document_id IN "
            "(SELECT id FROM ai_documents WHERE source_type IN "
            "('CUSTOMER_COMPLAINT','DEBIT_NOTE'))"))
        bind.execute(sa.text(
            "DELETE FROM ai_documents WHERE source_type IN "
            "('CUSTOMER_COMPLAINT','DEBIT_NOTE')"))
    _set_ai_check(values or list(_AI_BASE))
    op.drop_index("ix_debit_line_note", table_name="debit_note_lines")
    op.drop_table("debit_note_lines")
    op.drop_index("ix_debit_status_created", table_name="debit_notes")
    op.drop_index("ix_debit_complaint_status",
                  table_name="debit_notes")
    op.drop_table("debit_notes")
    op.drop_index("ix_complaint_assigned_status",
                  table_name="customer_complaints")
    op.drop_index("ix_complaint_ncr",
                  table_name="customer_complaints")
    op.drop_index("ix_complaint_part_status",
                  table_name="customer_complaints")
    op.drop_index("ix_complaint_customer",
                  table_name="customer_complaints")
    op.drop_index("ix_complaint_status_created",
                  table_name="customer_complaints")
    op.drop_table("customer_complaints")
    # PostgreSQL enum types are not dropped with the tables.
    if bind.dialect.name == "postgresql":
        for enum_name in ("debit_charge_type", "debit_note_status",
                          "complaint_status", "complaint_severity"):
            op.execute(f"DROP TYPE IF EXISTS {enum_name}")
