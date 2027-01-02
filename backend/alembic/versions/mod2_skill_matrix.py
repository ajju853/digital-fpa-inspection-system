"""Module 2: Operator Skill Matrix / ILUO.

Additive: skill_policies (versioned; DEMO WARN default is created
lazily by skill_service.ensure_policy, not seeded here) +
skill_certifications (UNIQUE user+machine, four-eyes CHECK
assessed_by <> user_id) + skill_overrides (approver <> operator)
+ inspections.skill_warning JSON stamp + ai_documents source_type
check widened for the allowlisted SKILL_CERT extractor.
Permissions are seeded idempotently by app.seed, not here.

SQLite + PostgreSQL safe (batch_alter_table for the check
constraint swap; no enum types, plain strings + CHECKs).

Revision ID: mod2_skill_matrix
Revises: mod1_dispatch_gate
"""
from alembic import op
import sqlalchemy as sa

revision = "mod2_skill_matrix"
down_revision = "mod1_dispatch_gate"
branch_labels = None
depends_on = None

_AI_SOURCE_OLD = (
    "source_type IN ('TEMPLATE','GOLDEN','GAUGE','INSPECTION',"
    "'NCR','SCAR','GRN','SOP')")
_AI_SOURCE_NEW = (
    "source_type IN ('TEMPLATE','GOLDEN','GAUGE','INSPECTION',"
    "'NCR','SCAR','GRN','SOP','SKILL_CERT')")


def upgrade() -> None:
    op.create_table(
        "skill_policies",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("enforcement_mode", sa.String(length=8),
                  server_default="WARN", nullable=False),
        sa.Column("min_independent_level", sa.String(length=1),
                  server_default="L", nullable=False),
        sa.Column("expiry_warn_days", sa.Integer(),
                  server_default="30", nullable=False),
        sa.Column("default_validity_months", sa.Integer(),
                  server_default="12", nullable=False),
        sa.Column("is_demo", sa.Boolean(),
                  server_default=sa.true(), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  nullable=False),
        sa.CheckConstraint("enforcement_mode IN ('WARN','BLOCK')",
                           name="ck_skill_policy_mode"),
        sa.CheckConstraint(
            "min_independent_level IN ('0','I','L','U','O')",
            name="ck_skill_policy_min_level"),
        sa.CheckConstraint(
            "expiry_warn_days >= 0 AND expiry_warn_days <= 365",
            name="ck_skill_policy_warn_days"),
        sa.CheckConstraint(
            "default_validity_months >= 1"
            " AND default_validity_months <= 120",
            name="ck_skill_policy_validity"),
        sa.UniqueConstraint("version_no",
                            name="uq_skill_policy_version"),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"]),
    )
    op.create_table(
        "skill_certifications",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("machine_id", sa.Uuid(), nullable=False),
        sa.Column("level", sa.String(length=1), nullable=False),
        sa.Column("certified_at", sa.DateTime(timezone=True),
                  nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True),
                  nullable=True),
        sa.Column("assessed_by", sa.Uuid(), nullable=True),
        sa.Column("evidence_storage_key", sa.String(length=512),
                  nullable=True),
        sa.Column("status", sa.String(length=16),
                  server_default="ACTIVE", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  nullable=False),
        sa.UniqueConstraint("user_id", "machine_id",
                            name="uq_skill_cert_user_machine"),
        sa.CheckConstraint("level IN ('0','I','L','U','O')",
                           name="ck_skill_cert_level"),
        sa.CheckConstraint("status IN ('ACTIVE','REVOKED')",
                           name="ck_skill_cert_status"),
        sa.CheckConstraint(
            "assessed_by IS NULL OR assessed_by <> user_id",
            name="ck_skill_cert_no_self_assess"),
        sa.CheckConstraint(
            "certified_at IS NULL OR expires_at IS NULL"
            " OR expires_at > certified_at",
            name="ck_skill_cert_dates"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["machine_id"], ["machines.id"]),
        sa.ForeignKeyConstraint(["assessed_by"], ["users.id"]),
    )
    op.create_index("ix_skill_cert_machine_level",
                    "skill_certifications",
                    ["machine_id", "level", "status"])
    op.create_index("ix_skill_cert_expires", "skill_certifications",
                    ["expires_at", "status"])
    op.create_index("ix_skill_cert_user", "skill_certifications",
                    ["user_id"])
    op.create_table(
        "skill_overrides",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("machine_id", sa.Uuid(), nullable=False),
        sa.Column("inspection_id", sa.Uuid(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("approved_by", sa.Uuid(), nullable=False),
        sa.Column("valid_until", sa.DateTime(timezone=True),
                  nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  nullable=False),
        sa.CheckConstraint("approved_by <> user_id",
                           name="ck_skill_override_no_self_approve"),
        sa.CheckConstraint("valid_until > created_at",
                           name="ck_skill_override_window"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["machine_id"], ["machines.id"]),
        sa.ForeignKeyConstraint(["inspection_id"], ["inspections.id"]),
        sa.ForeignKeyConstraint(["approved_by"], ["users.id"]),
    )
    op.create_index("ix_skill_override_user_machine_until",
                    "skill_overrides",
                    ["user_id", "machine_id", "valid_until"])
    op.create_index("ix_skill_override_inspection", "skill_overrides",
                    ["inspection_id"])
    op.add_column("inspections",
                  sa.Column("skill_warning", sa.JSON(), nullable=True))
    with op.batch_alter_table("ai_documents") as batch:
        batch.drop_constraint("ck_ai_doc_source_type", type_="check")
        batch.create_check_constraint("ck_ai_doc_source_type",
                                      _AI_SOURCE_NEW)


def downgrade() -> None:
    # SKILL_CERT index rows are derived data; remove them so the
    # narrower source_type check can be restored.
    op.execute(
        "DELETE FROM ai_chunks WHERE document_id IN "
        "(SELECT id FROM ai_documents WHERE source_type = 'SKILL_CERT')")
    op.execute(
        "DELETE FROM ai_documents WHERE source_type = 'SKILL_CERT'")
    with op.batch_alter_table("ai_documents") as batch:
        batch.drop_constraint("ck_ai_doc_source_type", type_="check")
        batch.create_check_constraint("ck_ai_doc_source_type",
                                      _AI_SOURCE_OLD)
    op.drop_column("inspections", "skill_warning")
    op.drop_index("ix_skill_override_inspection",
                  table_name="skill_overrides")
    op.drop_index("ix_skill_override_user_machine_until",
                  table_name="skill_overrides")
    op.drop_table("skill_overrides")
    op.drop_index("ix_skill_cert_user",
                  table_name="skill_certifications")
    op.drop_index("ix_skill_cert_expires",
                  table_name="skill_certifications")
    op.drop_index("ix_skill_cert_machine_level",
                  table_name="skill_certifications")
    op.drop_table("skill_certifications")
    op.drop_table("skill_policies")
