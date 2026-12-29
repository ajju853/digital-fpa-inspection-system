"""Phase 2: Containment / Quarantine hold + custody ledger.

Additive only: quarantine_records + append-only quarantine_movements.
Permissions are seeded idempotently by app.seed (permissions.py +
seed reconcile), not by this migration.

Revision ID: d5e6f7a8b9c0
Revises: c9d1e2f3a4b5
"""
from alembic import op
import sqlalchemy as sa

revision = "d5e6f7a8b9c0"
down_revision = "c9d1e2f3a4b5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "quarantine_records",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("hold_tag_no", sa.String(length=32), nullable=False),
        sa.Column("client_event_id", sa.String(length=128), nullable=False),
        sa.Column("inspection_id", sa.Uuid(), nullable=True),
        sa.Column("ncr_id", sa.Uuid(), nullable=True),
        sa.Column("machine_id", sa.Uuid(), nullable=False),
        sa.Column("area_id", sa.Uuid(), nullable=False),
        sa.Column("part_id", sa.Uuid(), nullable=False),
        sa.Column("part_revision_id", sa.Uuid(), nullable=True),
        sa.Column("batch_lot", sa.String(length=128), nullable=False),
        sa.Column("material_lot", sa.String(length=128), nullable=True),
        sa.Column("supplier_lot", sa.String(length=128), nullable=True),
        sa.Column("internal_barcode", sa.String(length=128), nullable=True),
        sa.Column("external_barcode", sa.String(length=128), nullable=True),
        sa.Column("bin_card_barcode", sa.String(length=128), nullable=True),
        sa.Column("qty_initial", sa.Numeric(precision=14, scale=3),
                  nullable=False),
        sa.Column("qty_remaining", sa.Numeric(precision=14, scale=3),
                  nullable=False),
        sa.Column("qty_unit",
                  sa.Enum("PCS", "KG", "BIN", name="quarantine_qty_unit"),
                  nullable=False),
        sa.Column("status",
                  sa.Enum("HOLD", "PARTIAL_RELEASE", "RELEASED",
                          "REWORKED", "SCRAPPED",
                          name="quarantine_status"),
                  nullable=False),
        sa.Column("current_location", sa.String(length=255),
                  nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("held_by", sa.Uuid(), nullable=False),
        sa.Column("released_by", sa.Uuid(), nullable=True),
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("release_remarks", sa.Text(), nullable=True),
        sa.Column("disposition", sa.String(length=32), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("qty_initial > 0",
                           name="ck_quarantine_qty_initial"),
        sa.CheckConstraint(
            "qty_remaining >= 0 AND qty_remaining <= qty_initial",
            name="ck_quarantine_qty_remaining"),
        sa.ForeignKeyConstraint(["area_id"], ["production_areas.id"]),
        sa.ForeignKeyConstraint(["held_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["inspection_id"], ["inspections.id"]),
        sa.ForeignKeyConstraint(["machine_id"], ["machines.id"]),
        sa.ForeignKeyConstraint(["part_id"], ["parts.id"]),
        sa.ForeignKeyConstraint(["part_revision_id"],
                                ["part_revisions.id"]),
        sa.ForeignKeyConstraint(["released_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("client_event_id",
                            name="uq_quarantine_client_event"),
        sa.UniqueConstraint("hold_tag_no", name="uq_quarantine_hold_tag"),
    )
    op.create_index("ix_quarantine_inspection", "quarantine_records",
                    ["inspection_id"])
    op.create_index("ix_quarantine_machine_part_batch",
                    "quarantine_records",
                    ["machine_id", "part_id", "batch_lot"])
    op.create_index("ix_quarantine_status_created", "quarantine_records",
                    ["status", "created_at"])
    op.create_index("ix_quarantine_status_machine", "quarantine_records",
                    ["status", "machine_id"])
    op.create_table(
        "quarantine_movements",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("quarantine_id", sa.Uuid(), nullable=False),
        sa.Column("movement_type",
                  sa.Enum("HOLD_IN", "MOVE_LOCATION", "SORT_OK", "SORT_NG",
                          "REWORK_OUT", "SCRAP_OUT", "RELEASE_OUT",
                          name="quarantine_movement_type"),
                  nullable=False),
        sa.Column("qty_delta", sa.Numeric(precision=14, scale=3),
                  nullable=False),
        sa.Column("qty_after", sa.Numeric(precision=14, scale=3),
                  nullable=False),
        sa.Column("from_location", sa.String(length=255), nullable=True),
        sa.Column("to_location", sa.String(length=255), nullable=True),
        sa.Column("remarks", sa.Text(), nullable=True),
        sa.Column("photo_key", sa.String(length=512), nullable=True),
        sa.Column("client_event_id", sa.String(length=128), nullable=True),
        sa.Column("performed_by", sa.Uuid(), nullable=False),
        sa.Column("verified_by", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["performed_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["quarantine_id"],
                                ["quarantine_records.id"]),
        sa.ForeignKeyConstraint(["verified_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("client_event_id",
                            name="uq_quarantine_movement_client_event"),
    )
    op.create_index("ix_quarantine_movement_record_created",
                    "quarantine_movements",
                    ["quarantine_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_quarantine_movement_record_created",
                  table_name="quarantine_movements")
    op.drop_table("quarantine_movements")
    op.drop_index("ix_quarantine_status_machine",
                  table_name="quarantine_records")
    op.drop_index("ix_quarantine_status_created",
                  table_name="quarantine_records")
    op.drop_index("ix_quarantine_machine_part_batch",
                  table_name="quarantine_records")
    op.drop_index("ix_quarantine_inspection",
                  table_name="quarantine_records")
    op.drop_table("quarantine_records")
