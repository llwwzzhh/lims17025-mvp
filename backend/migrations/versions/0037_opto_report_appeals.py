"""Link independent laboratory complaints to customer optocoupler reports."""
from alembic import op
import sqlalchemy as sa

revision = "0037_opto_report_appeals"
down_revision = "0036_opto_report_delivery"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "laboratory_complaints",
        sa.Column("laboratory_report_id", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        "fk_laboratory_complaints_opto_report",
        "laboratory_complaints", "laboratory_optocoupler_reports",
        ["laboratory_report_id"], ["id"],
    )
    op.create_index(
        "ix_laboratory_complaints_laboratory_report_id",
        "laboratory_complaints", ["laboratory_report_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_laboratory_complaints_laboratory_report_id", table_name="laboratory_complaints")
    op.drop_constraint("fk_laboratory_complaints_opto_report", "laboratory_complaints", type_="foreignkey")
    op.drop_column("laboratory_complaints", "laboratory_report_id")
