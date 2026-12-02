"""Create immutable archive for independently verified historical delivery PDFs."""
from alembic import op
import sqlalchemy as sa

revision = "0103_legacy_delivery_pdf_artifacts"
down_revision = "0102_legacy_report_snapshot_verification"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "laboratory_optocoupler_legacy_delivery_artifacts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "delivery_id", sa.Integer(),
            sa.ForeignKey("laboratory_optocoupler_report_deliveries.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "report_id", sa.Integer(),
            sa.ForeignKey("laboratory_optocoupler_reports.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("snapshot_sha256", sa.String(length=64), nullable=False),
        sa.Column("pdf_sha256", sa.String(length=64), nullable=False),
        sa.Column("pdf_content", sa.LargeBinary(), nullable=False),
        sa.Column("evidence_reference", sa.String(length=1000), nullable=False),
        sa.Column("verification_notes", sa.Text(), nullable=False),
        sa.Column(
            "verified_by", sa.Integer(),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("delivery_id", name="uq_lab_opto_legacy_delivery_artifact"),
    )
    op.create_index(
        "ix_laboratory_optocoupler_legacy_delivery_artifacts_report_id",
        "laboratory_optocoupler_legacy_delivery_artifacts", ["report_id"],
    )


def downgrade():
    op.drop_index(
        "ix_laboratory_optocoupler_legacy_delivery_artifacts_report_id",
        table_name="laboratory_optocoupler_legacy_delivery_artifacts",
    )
    op.drop_table("laboratory_optocoupler_legacy_delivery_artifacts")
