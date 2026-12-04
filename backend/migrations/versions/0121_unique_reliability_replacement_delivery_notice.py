"""Prevent a replacement delivery from being linked to multiple notices."""
from alembic import op

revision = "0121_unique_reliability_replacement_delivery_notice"
down_revision = "0120_reliability_report_pdf_artifact"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_lab_rel_notice_replacement_delivery",
        "laboratory_reliability_report_notices",
        ["replacement_delivery_id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_lab_rel_notice_replacement_delivery",
        "laboratory_reliability_report_notices",
        type_="unique",
    )
