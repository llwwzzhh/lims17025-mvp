"""Persist exact immutable PDF artifacts for customer report deliveries."""
from alembic import op
import sqlalchemy as sa

revision = "0101_immutable_report_pdf_artifacts"
down_revision = "0100_unique_calibration_restriction_notices"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "laboratory_optocoupler_report_artifacts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "delivery_id",
            sa.Integer(),
            sa.ForeignKey("laboratory_optocoupler_report_deliveries.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "report_id",
            sa.Integer(),
            sa.ForeignKey("laboratory_optocoupler_reports.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("snapshot_sha256", sa.String(length=64), nullable=False),
        sa.Column("pdf_sha256", sa.String(length=64), nullable=False),
        sa.Column("pdf_content", sa.LargeBinary(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("delivery_id", name="uq_lab_opto_report_artifact_delivery"),
    )
    op.create_index(
        "ix_laboratory_optocoupler_report_artifacts_delivery_id",
        "laboratory_optocoupler_report_artifacts", ["delivery_id"], unique=True,
    )
    op.create_index(
        "ix_laboratory_optocoupler_report_artifacts_report_id",
        "laboratory_optocoupler_report_artifacts", ["report_id"], unique=False,
    )


def downgrade():
    op.drop_index(
        "ix_laboratory_optocoupler_report_artifacts_report_id",
        table_name="laboratory_optocoupler_report_artifacts",
    )
    op.drop_index(
        "ix_laboratory_optocoupler_report_artifacts_delivery_id",
        table_name="laboratory_optocoupler_report_artifacts",
    )
    op.drop_table("laboratory_optocoupler_report_artifacts")
