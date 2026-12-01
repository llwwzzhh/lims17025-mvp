"""Create immutable reliability report snapshots with independent approval."""
from alembic import op
import sqlalchemy as sa

revision = "0017_reliability_reports"
down_revision = "0016_reliability_schedule"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ic_reliability_reports",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("report_code", sa.String(length=80), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("study_id", sa.Integer(), sa.ForeignKey("ic_reliability_studies.id"), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="draft"),
        sa.Column("content", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("technical_reviewed_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("technical_reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approved_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("report_code", "version", name="uq_ic_reliability_report_code_version"),
    )
    op.create_index("ix_ic_reliability_reports_report_code", "ic_reliability_reports", ["report_code"])
    op.create_index("ix_ic_reliability_reports_study_id", "ic_reliability_reports", ["study_id"])
    op.create_index("ix_ic_reliability_reports_status", "ic_reliability_reports", ["status"])


def downgrade() -> None:
    op.drop_index("ix_ic_reliability_reports_status", table_name="ic_reliability_reports")
    op.drop_index("ix_ic_reliability_reports_study_id", table_name="ic_reliability_reports")
    op.drop_index("ix_ic_reliability_reports_report_code", table_name="ic_reliability_reports")
    op.drop_table("ic_reliability_reports")
