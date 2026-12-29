"""Phase 1: FPA validity + PROCESS trigger + inspection kind + release gate.

Additive only:
- production_change_events.previous_process / new_process (nullable)
- fpa_validity_policies (versioned validity/release-gate policy)
- inspections.valid_until (nullable; stamped on approval going forward,
  existing APPROVED rows are never modified or backfilled)
- inspections.inspection_kind (FPA|PATROL|CHANGEOVER, default 'FPA' so
  every existing record stays FPA and first-pass KPIs are unchanged)

Revision ID: c9d1e2f3a4b5
Revises: a7c3e9f1b2d4
"""
from alembic import op
import sqlalchemy as sa

revision = "c9d1e2f3a4b5"
down_revision = "a7c3e9f1b2d4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("production_change_events",
                  sa.Column("previous_process", sa.String(length=128),
                            nullable=True))
    op.add_column("production_change_events",
                  sa.Column("new_process", sa.String(length=128),
                            nullable=True))
    op.create_table(
        "fpa_validity_policies",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("is_demo", sa.Boolean(), nullable=False),
        sa.Column("validity_hours", sa.Integer(), nullable=False),
        sa.Column("expiring_soon_minutes", sa.Integer(), nullable=False),
        sa.Column("expire_on_shift_change", sa.Boolean(), nullable=False),
        sa.Column("block_on_expired", sa.Boolean(), nullable=False),
        sa.Column("block_on_missing_fpa", sa.Boolean(), nullable=False),
        sa.Column("block_on_open_requirement", sa.Boolean(), nullable=False),
        sa.Column("block_on_quarantine", sa.Boolean(), nullable=False),
        sa.Column("block_on_changeover", sa.Boolean(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("version"),
    )
    op.add_column("inspections",
                  sa.Column("valid_until", sa.DateTime(timezone=True),
                            nullable=True))
    op.add_column(
        "inspections",
        sa.Column("inspection_kind",
                  sa.Enum("FPA", "PATROL", "CHANGEOVER",
                          name="inspection_kind"),
                  server_default="FPA", nullable=False))


def downgrade() -> None:
    op.drop_column("inspections", "inspection_kind")
    op.drop_column("inspections", "valid_until")
    op.drop_table("fpa_validity_policies")
    op.drop_column("production_change_events", "new_process")
    op.drop_column("production_change_events", "previous_process")
