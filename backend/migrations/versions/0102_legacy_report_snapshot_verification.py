"""Create append-only independent verification records for legacy report snapshots."""
from alembic import op
import sqlalchemy as sa

revision = "0102_legacy_report_snapshot_verification"
down_revision = "0101_immutable_report_pdf_artifacts"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "laboratory_optocoupler_legacy_snapshot_verifications",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "report_id", sa.Integer(),
            sa.ForeignKey("laboratory_optocoupler_reports.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("snapshot_sha256", sa.String(length=64), nullable=False),
        sa.Column("evidence_reference", sa.String(length=1000), nullable=False),
        sa.Column("verification_notes", sa.Text(), nullable=False),
        sa.Column(
            "verified_by", sa.Integer(),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("report_id", name="uq_lab_opto_legacy_snapshot_verification_report"),
    )


def downgrade():
    op.drop_table("laboratory_optocoupler_legacy_snapshot_verifications")
