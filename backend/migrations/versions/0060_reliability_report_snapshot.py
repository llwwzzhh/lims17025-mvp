"""Add immutable customer-sample reliability report snapshots and approvals."""
from alembic import op
import sqlalchemy as sa

revision = "0060_rel_report"
down_revision = "0059_lab_rel_events"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "laboratory_reliability_reports",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("report_code", sa.String(length=100), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("study_id", sa.Integer(), sa.ForeignKey("laboratory_reliability_studies.id"), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("content", sa.JSON(), nullable=False),
        sa.Column("snapshot_sha256", sa.String(length=64), nullable=False),
        sa.Column("revision_reason", sa.Text(), nullable=True),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("technical_reviewed_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("technical_reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approved_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("report_code", "version", name="uq_lab_reliability_report_code_version"),
    )
    op.create_index("ix_laboratory_reliability_reports_report_code", "laboratory_reliability_reports", ["report_code"])
    op.create_index("ix_laboratory_reliability_reports_study_id", "laboratory_reliability_reports", ["study_id"])
    op.create_index("ix_laboratory_reliability_reports_status", "laboratory_reliability_reports", ["status"])
    op.create_index("ix_laboratory_reliability_reports_snapshot_sha256", "laboratory_reliability_reports", ["snapshot_sha256"])


def downgrade() -> None:
    op.drop_index("ix_laboratory_reliability_reports_snapshot_sha256", table_name="laboratory_reliability_reports")
    op.drop_index("ix_laboratory_reliability_reports_status", table_name="laboratory_reliability_reports")
    op.drop_index("ix_laboratory_reliability_reports_study_id", table_name="laboratory_reliability_reports")
    op.drop_index("ix_laboratory_reliability_reports_report_code", table_name="laboratory_reliability_reports")
    op.drop_table("laboratory_reliability_reports")
