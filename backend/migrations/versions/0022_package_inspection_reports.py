"""Create immutable package inspection report snapshots."""
from alembic import op
import sqlalchemy as sa

revision = "0022_package_inspection_reports"
down_revision = "0021_pkg_inspection_profile_link"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ic_package_inspection_reports",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("report_code", sa.String(length=80), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("lot_id", sa.Integer(), sa.ForeignKey("ic_lots.id"), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="draft"),
        sa.Column("content", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("technical_reviewed_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("technical_reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approved_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("report_code", "version", name="uq_ic_package_inspection_report_code_version"),
    )
    op.create_index("ix_ic_package_inspection_reports_report_code", "ic_package_inspection_reports", ["report_code"])
    op.create_index("ix_ic_package_inspection_reports_lot_id", "ic_package_inspection_reports", ["lot_id"])
    op.create_index("ix_ic_package_inspection_reports_status", "ic_package_inspection_reports", ["status"])


def downgrade() -> None:
    op.drop_index("ix_ic_package_inspection_reports_status", table_name="ic_package_inspection_reports")
    op.drop_index("ix_ic_package_inspection_reports_lot_id", table_name="ic_package_inspection_reports")
    op.drop_index("ix_ic_package_inspection_reports_report_code", table_name="ic_package_inspection_reports")
    op.drop_table("ic_package_inspection_reports")
