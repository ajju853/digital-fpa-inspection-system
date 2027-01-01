"""SOP retire status + fallback parser label."""
from alembic import op

revision = "e7f8a9b0c1d2"
down_revision = "d6e7f8a9b0c1"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("sop_versions") as batch:
        batch.drop_constraint("ck_sop_version_status", type_="check")
        batch.create_check_constraint(
            "ck_sop_version_status",
            "status IN ('DRAFT','OCR_CHECK','PENDING','APPROVED',"
            "'ARCHIVED','REJECTED')")
        batch.drop_constraint("ck_sop_version_parser", type_="check")
        batch.create_check_constraint(
            "ck_sop_version_parser",
            "parser IN ('PYPDF','OCR','FALLBACK')")


def downgrade():
    with op.batch_alter_table("sop_versions") as batch:
        batch.drop_constraint("ck_sop_version_parser", type_="check")
        batch.create_check_constraint(
            "ck_sop_version_parser", "parser IN ('PYPDF','OCR')")
        batch.drop_constraint("ck_sop_version_status", type_="check")
        batch.create_check_constraint(
            "ck_sop_version_status",
            "status IN ('DRAFT','OCR_CHECK','PENDING','APPROVED',"
            "'ARCHIVED')")
