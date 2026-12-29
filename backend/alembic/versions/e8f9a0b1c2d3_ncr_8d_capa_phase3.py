"""Phase 3: NCR + 8D / CAPA (severity-based).

Additive only: ncr_records + ncr_five_whys + capa_actions, plus the
real FK quarantine_records.ncr_id -> ncr_records.id (the column
existed since Phase 2 without an FK; batch mode recreates the
table on SQLite, plain ALTER on PostgreSQL). Severity discipline:
MINOR = correction/containment only; MAJOR/CRITICAL = full 8D +
5-Why + CAPA + effectiveness PASS before closure (enforced in
app.ncr_service). Permissions are seeded idempotently by app.seed
(permissions.py + seed reconcile), not by this migration.

Revision ID: e8f9a0b1c2d3
Revises: d5e6f7a8b9c0
"""
from alembic import op
import sqlalchemy as sa

revision = "e8f9a0b1c2d3"
down_revision = "d5e6f7a8b9c0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ncr_records",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("ncr_number", sa.String(length=32), nullable=False),
        sa.Column("client_event_id", sa.String(length=128),
                  nullable=False),
        sa.Column("source_type",
                  sa.Enum("FPA_NG", "PATROL_NG", "REPEAT_ALERT",
                          "MANUAL", name="ncr_source_type"),
                  nullable=False),
        sa.Column("inspection_id", sa.Uuid(), nullable=True),
        sa.Column("quarantine_id", sa.Uuid(), nullable=True),
        sa.Column("alert_id", sa.Uuid(), nullable=True),
        sa.Column("machine_id", sa.Uuid(), nullable=False),
        sa.Column("area_id", sa.Uuid(), nullable=False),
        sa.Column("part_id", sa.Uuid(), nullable=False),
        sa.Column("part_revision_id", sa.Uuid(), nullable=True),
        sa.Column("severity",
                  sa.Enum("MINOR", "MAJOR", "CRITICAL",
                          name="ncr_severity"),
                  nullable=False),
        sa.Column("status",
                  sa.Enum("OPEN", "CLOSED", "CANCELLED",
                          name="ncr_status"),
                  nullable=False),
        sa.Column("current_stage",
                  sa.Enum("D1", "D2", "D3", "D4", "D5", "D6", "D7",
                          "D8", name="ncr_stage"),
                  nullable=False),
        sa.Column("problem_statement", sa.Text(), nullable=False),
        sa.Column("containment_summary", sa.Text(), nullable=True),
        sa.Column("preventive_summary", sa.Text(), nullable=True),
        sa.Column("team_user_ids", sa.JSON(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("effectiveness_status",
                  sa.Enum("NOT_CHECKED", "PASS", "FAIL",
                          name="ncr_effectiveness_status"),
                  nullable=False),
        sa.Column("effectiveness_note", sa.Text(), nullable=True),
        sa.Column("effectiveness_checked_by", sa.Uuid(), nullable=True),
        sa.Column("effectiveness_checked_at",
                  sa.DateTime(timezone=True), nullable=True),
        sa.Column("effectiveness_due_date", sa.Date(), nullable=True),
        sa.Column("closed_by", sa.Uuid(), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True),
                  nullable=True),
        sa.Column("closure_note", sa.Text(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  nullable=False),
        sa.ForeignKeyConstraint(["alert_id"],
                                ["repeat_defect_alerts.id"]),
        sa.ForeignKeyConstraint(["area_id"], ["production_areas.id"]),
        sa.ForeignKeyConstraint(["closed_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["effectiveness_checked_by"],
                                ["users.id"]),
        sa.ForeignKeyConstraint(["inspection_id"], ["inspections.id"]),
        sa.ForeignKeyConstraint(["machine_id"], ["machines.id"]),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["part_id"], ["parts.id"]),
        sa.ForeignKeyConstraint(["part_revision_id"],
                                ["part_revisions.id"]),
        sa.ForeignKeyConstraint(["quarantine_id"],
                                ["quarantine_records.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("client_event_id",
                            name="uq_ncr_client_event"),
        sa.UniqueConstraint("ncr_number", name="uq_ncr_number"),
    )
    op.create_index("ix_ncr_inspection", "ncr_records",
                    ["inspection_id"])
    op.create_index("ix_ncr_machine_status", "ncr_records",
                    ["machine_id", "status"])
    op.create_index("ix_ncr_owner_status", "ncr_records",
                    ["owner_id", "status"])
    op.create_index("ix_ncr_quarantine", "ncr_records",
                    ["quarantine_id"])
    op.create_index("ix_ncr_stage_created", "ncr_records",
                    ["current_stage", "created_at"])
    op.create_index("ix_ncr_status_severity", "ncr_records",
                    ["status", "severity"])
    op.create_table(
        "ncr_five_whys",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("ncr_id", sa.Uuid(), nullable=False),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=False),
        sa.Column("evidence_note", sa.Text(), nullable=True),
        sa.Column("is_root_cause", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  nullable=False),
        sa.CheckConstraint("level >= 1 AND level <= 5",
                           name="ck_ncr_five_why_level"),
        sa.ForeignKeyConstraint(["ncr_id"], ["ncr_records.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("ncr_id", "level",
                            name="uq_ncr_five_why_level"),
    )
    op.create_index("ix_ncr_five_why_ncr", "ncr_five_whys", ["ncr_id"])
    op.create_table(
        "capa_actions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("ncr_id", sa.Uuid(), nullable=False),
        sa.Column("action_type",
                  sa.Enum("CONTAINMENT", "CORRECTION", "CORRECTIVE",
                          "PREVENTIVE", name="capa_action_type"),
                  nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("status",
                  sa.Enum("OPEN", "IN_PROGRESS", "DONE", "VERIFIED",
                          name="capa_action_status"),
                  nullable=False),
        sa.Column("completion_note", sa.Text(), nullable=True),
        sa.Column("evidence_photo_key", sa.String(length=512),
                  nullable=True),
        sa.Column("evidence_content_type", sa.String(length=64),
                  nullable=True),
        sa.Column("evidence_sha256", sa.String(length=64),
                  nullable=True),
        sa.Column("evidence_size_bytes", sa.Integer(), nullable=True),
        sa.Column("completed_by", sa.Uuid(), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True),
                  nullable=True),
        sa.Column("completion_client_event_id",
                  sa.String(length=128), nullable=True),
        sa.Column("verified_by", sa.Uuid(), nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True),
                  nullable=True),
        sa.Column("verification_note", sa.Text(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  nullable=False),
        sa.CheckConstraint(
            "verified_by IS NULL OR verified_by <> owner_id",
            name="ck_capa_four_eyes"),
        sa.ForeignKeyConstraint(["completed_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["ncr_id"], ["ncr_records.id"]),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["verified_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("completion_client_event_id",
                            name="uq_capa_completion_client_event"),
    )
    op.create_index("ix_capa_ncr_status", "capa_actions",
                    ["ncr_id", "status"])
    op.create_index("ix_capa_owner_status_due", "capa_actions",
                    ["owner_id", "status", "due_date"])
    # Real FK for the Phase 2 containment -> NCR link.
    with op.batch_alter_table("quarantine_records") as batch_op:
        batch_op.create_foreign_key(
            "fk_quarantine_records_ncr_id", "ncr_records",
            ["ncr_id"], ["id"])


def downgrade() -> None:
    with op.batch_alter_table("quarantine_records") as batch_op:
        batch_op.drop_constraint("fk_quarantine_records_ncr_id",
                                 type_="foreignkey")
    op.drop_index("ix_capa_owner_status_due", table_name="capa_actions")
    op.drop_index("ix_capa_ncr_status", table_name="capa_actions")
    op.drop_table("capa_actions")
    op.drop_index("ix_ncr_five_why_ncr", table_name="ncr_five_whys")
    op.drop_table("ncr_five_whys")
    op.drop_index("ix_ncr_status_severity", table_name="ncr_records")
    op.drop_index("ix_ncr_stage_created", table_name="ncr_records")
    op.drop_index("ix_ncr_quarantine", table_name="ncr_records")
    op.drop_index("ix_ncr_owner_status", table_name="ncr_records")
    op.drop_index("ix_ncr_machine_status", table_name="ncr_records")
    op.drop_index("ix_ncr_inspection", table_name="ncr_records")
    op.drop_table("ncr_records")
