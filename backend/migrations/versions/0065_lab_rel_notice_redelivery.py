"""Link customer supersession notices to replacement report delivery evidence."""
from alembic import op
import sqlalchemy as sa

revision = "0065_lab_rel_notice_redelivery"
down_revision = "0064_lab_rel_report_notice"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "laboratory_reliability_report_notices",
        sa.Column("replacement_delivery_id", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        "fk_lab_rel_notice_replacement_delivery",
        "laboratory_reliability_report_notices",
        "laboratory_reliability_report_deliveries",
        ["replacement_delivery_id"], ["id"],
    )
    op.create_index(
        "ix_laboratory_reliability_report_notices_replacement_delivery_id",
        "laboratory_reliability_report_notices",
        ["replacement_delivery_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("ix_laboratory_reliability_report_notices_replacement_delivery_id", table_name="laboratory_reliability_report_notices")
    op.drop_constraint("fk_lab_rel_notice_replacement_delivery", "laboratory_reliability_report_notices", type_="foreignkey")
    op.drop_column("laboratory_reliability_report_notices", "replacement_delivery_id")
