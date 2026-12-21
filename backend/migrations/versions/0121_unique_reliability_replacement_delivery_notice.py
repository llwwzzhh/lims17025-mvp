"""Prevent a replacement delivery from being linked to multiple notices."""
from alembic import op

revision = "0121_unique_reliability_replacement_delivery_notice"
down_revision = "0120_reliability_report_pdf_artifact"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("laboratory_reliability_report_notices") as batch_op:
        batch_op.create_unique_constraint(
            "uq_lab_rel_notice_replacement_delivery",
            ["replacement_delivery_id"],
        )


def downgrade() -> None:
    with op.batch_alter_table("laboratory_reliability_report_notices") as batch_op:
        batch_op.drop_constraint(
            "uq_lab_rel_notice_replacement_delivery",
            type_="unique",
        )
