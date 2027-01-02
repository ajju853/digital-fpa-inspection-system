"""Module 3: COPQ Cockpit cost master, rates and ledger.

Additive only: part_cost_masters + copq_cost_rates +
copq_ledger_entries. Permissions (copq:read / copq:configure) are
seeded idempotently by app.seed (permissions.py + seed reconcile),
not by this migration. No AI extractor is registered for COPQ data.

Revision ID: mod3_copq_cockpit
Revises: mod2_skill_matrix
"""
from alembic import op
import sqlalchemy as sa

revision = "mod3_copq_cockpit"
down_revision = "mod2_skill_matrix"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "part_cost_masters",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("part_id", sa.Uuid(), nullable=False),
        sa.Column("standard_cost_inr", sa.Numeric(12, 2), nullable=False),
        sa.Column("salvage_value_inr", sa.Numeric(12, 2),
                  server_default="0", nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("is_demo", sa.Boolean(), server_default=sa.false(),
                  nullable=False),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  nullable=False),
        sa.CheckConstraint("standard_cost_inr > 0",
                           name="ck_part_cost_std_positive"),
        sa.CheckConstraint(
            "salvage_value_inr >= 0 AND "
            "salvage_value_inr <= standard_cost_inr",
            name="ck_part_cost_salvage_range"),
        sa.ForeignKeyConstraint(["part_id"], ["parts.id"]),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_part_cost_part_effective", "part_cost_masters",
                    ["part_id", "effective_from"])
    op.create_table(
        "copq_cost_rates",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("rate_type",
                  sa.Enum("REWORK_HR", "SORT_HR", "MACHINE_HR",
                          name="copq_rate_type"),
                  nullable=False),
        sa.Column("area_id", sa.Uuid(), nullable=True),
        sa.Column("rate_inr_per_hr", sa.Numeric(12, 2), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("is_demo", sa.Boolean(), server_default=sa.false(),
                  nullable=False),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  nullable=False),
        sa.CheckConstraint("rate_inr_per_hr > 0",
                           name="ck_copq_rate_positive"),
        sa.ForeignKeyConstraint(["area_id"], ["production_areas.id"]),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_copq_rate_type_area_effective", "copq_cost_rates",
                    ["rate_type", "area_id", "effective_from"])
    op.create_table(
        "copq_ledger_entries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("failure_bucket",
                  sa.Enum("INTERNAL", "EXTERNAL",
                          name="copq_failure_bucket"),
                  nullable=False),
        sa.Column("cost_category",
                  sa.Enum("SCRAP", "REWORK", "DOWNTIME", "RTV",
                          "DEBIT_NOTE", "SORTING",
                          name="copq_cost_category"),
                  nullable=False),
        sa.Column("source_type", sa.String(64), nullable=False),
        sa.Column("source_id", sa.String(128), nullable=False),
        sa.Column("part_id", sa.Uuid(), nullable=True),
        sa.Column("machine_id", sa.Uuid(), nullable=True),
        sa.Column("area_id", sa.Uuid(), nullable=True),
        sa.Column("defect_label", sa.String(255), nullable=True),
        sa.Column("qty", sa.Numeric(14, 3), nullable=False),
        sa.Column("hours", sa.Numeric(10, 2), nullable=True),
        sa.Column("unit_cost_snapshot", sa.Numeric(12, 2), nullable=True),
        sa.Column("total_inr", sa.Numeric(14, 2), nullable=True),
        sa.Column("cost_status",
                  sa.Enum("PRICED", "UNPRICED", name="copq_cost_status"),
                  nullable=False),
        sa.Column("is_demo", sa.Boolean(), server_default=sa.false(),
                  nullable=False),
        sa.Column("event_date", sa.Date(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  nullable=False),
        sa.CheckConstraint("qty >= 0", name="ck_copq_ledger_qty"),
        sa.CheckConstraint(
            "(cost_status = 'PRICED' AND total_inr IS NOT NULL) OR "
            "(cost_status = 'UNPRICED' AND total_inr IS NULL)",
            name="ck_copq_ledger_priced_total"),
        sa.ForeignKeyConstraint(["part_id"], ["parts.id"]),
        sa.ForeignKeyConstraint(["machine_id"], ["machines.id"]),
        sa.ForeignKeyConstraint(["area_id"], ["production_areas.id"]),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("source_type", "source_id", "cost_category",
                            name="uq_copq_ledger_source"),
    )
    op.create_index("ix_copq_ledger_date_bucket_status",
                    "copq_ledger_entries",
                    ["event_date", "failure_bucket", "cost_status"])
    op.create_index("ix_copq_ledger_part_date", "copq_ledger_entries",
                    ["part_id", "event_date"])
    op.create_index("ix_copq_ledger_machine_date", "copq_ledger_entries",
                    ["machine_id", "event_date"])


def downgrade() -> None:
    op.drop_index("ix_copq_ledger_machine_date",
                  table_name="copq_ledger_entries")
    op.drop_index("ix_copq_ledger_part_date",
                  table_name="copq_ledger_entries")
    op.drop_index("ix_copq_ledger_date_bucket_status",
                  table_name="copq_ledger_entries")
    op.drop_table("copq_ledger_entries")
    op.drop_index("ix_copq_rate_type_area_effective",
                  table_name="copq_cost_rates")
    op.drop_table("copq_cost_rates")
    op.drop_index("ix_part_cost_part_effective",
                  table_name="part_cost_masters")
    op.drop_table("part_cost_masters")
    # Postgres keeps named enum types after DROP TABLE; SQLite has
    # none. Drop them explicitly so a re-upgrade cannot collide.
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for enum_name in ("copq_cost_status", "copq_cost_category",
                          "copq_failure_bucket", "copq_rate_type"):
            sa.Enum(name=enum_name).drop(bind, checkfirst=True)
