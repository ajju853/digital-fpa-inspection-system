"""Gauge certificate versioning (SEC-FPA-029).

Adds gauge_calibration_records.certificate_version: 0 = no certificate
attached, incremented on every accepted (re-)upload. Existing records
that already carry a certificate become version 1. Prior certificate
files are retained in storage; the audit log carries before/after
sha256 for each replacement.

Revision ID: a7c3e9f1b2d4
Revises: d4e5f6a7b8c9
"""
from alembic import op
import sqlalchemy as sa

revision = "a7c3e9f1b2d4"
down_revision = "d4e5f6a7b8c9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "gauge_calibration_records",
        sa.Column("certificate_version", sa.Integer(),
                  server_default="0", nullable=False))
    op.execute(
        "UPDATE gauge_calibration_records SET certificate_version = 1 "
        "WHERE certificate_object_key IS NOT NULL")


def downgrade() -> None:
    op.drop_column("gauge_calibration_records", "certificate_version")
