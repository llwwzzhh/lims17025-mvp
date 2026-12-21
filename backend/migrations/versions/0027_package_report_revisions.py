"""Add immutable revision lineage to package inspection reports."""
from alembic import op
import sqlalchemy as sa

revision = "0027_pkg_report_revisions"
down_revision = "0026_sample_receipt"
branch_labels = None
depends_on = None


def upgrade() -> None:
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("ic_package_inspection_reports")}
    if "revision_reason" not in columns:
        op.add_column("ic_package_inspection_reports", sa.Column("revision_reason", sa.String(length=2000), nullable=True))
    if "supersedes_report_id" not in columns:
        op.add_column("ic_package_inspection_reports", sa.Column("supersedes_report_id", sa.Integer(), nullable=True))
        op.create_foreign_key(
            "fk_ic_package_inspection_reports_supersedes_report_id",
            "ic_package_inspection_reports", "ic_package_inspection_reports",
            ["supersedes_report_id"], ["id"],
        )


def downgrade() -> None:
    constraints = {item["name"] for item in sa.inspect(op.get_bind()).get_foreign_keys("ic_package_inspection_reports")}
    if "fk_ic_package_inspection_reports_supersedes_report_id" in constraints:
        op.drop_constraint("fk_ic_package_inspection_reports_supersedes_report_id", "ic_package_inspection_reports", type_="foreignkey")
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("ic_package_inspection_reports")}
    if "supersedes_report_id" in columns:
        op.drop_column("ic_package_inspection_reports", "supersedes_report_id")
    if "revision_reason" in columns:
        op.drop_column("ic_package_inspection_reports", "revision_reason")
