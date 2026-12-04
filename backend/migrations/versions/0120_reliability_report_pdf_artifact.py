"""Retain immutable PDFs issued with reliability report deliveries."""
from alembic import op
import sqlalchemy as sa

revision = "0120_reliability_report_pdf_artifact"
down_revision = "0119_laboratory_test_stage"
branch_labels = None
depends_on = "0061_lab_rel_delivery"


def upgrade() -> None:
    op.create_table(
        "laboratory_reliability_report_artifacts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("delivery_id", sa.Integer(), sa.ForeignKey("laboratory_reliability_report_deliveries.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("report_id", sa.Integer(), sa.ForeignKey("laboratory_reliability_reports.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("snapshot_sha256", sa.String(length=64), nullable=False),
        sa.Column("pdf_sha256", sa.String(length=64), nullable=False),
        sa.Column("pdf_content", sa.LargeBinary(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("delivery_id", name="uq_lab_reliability_report_artifact_delivery"),
    )
    op.create_index(
        "ix_laboratory_reliability_report_artifacts_report_id",
        "laboratory_reliability_report_artifacts", ["report_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_laboratory_reliability_report_artifacts_report_id",
        table_name="laboratory_reliability_report_artifacts",
    )
    op.drop_table("laboratory_reliability_report_artifacts")
