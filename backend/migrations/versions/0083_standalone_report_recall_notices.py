"""Allow report recall notices without issuing a replacement report."""
from alembic import op
import sqlalchemy as sa

revision = "0083_standalone_report_recall_notices"
down_revision = "0082_method_change_impact"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "laboratory_optocoupler_report_notices", "replacement_report_id",
        existing_type=sa.Integer(), nullable=True,
    )
    op.alter_column(
        "laboratory_optocoupler_report_notices", "replacement_delivery_id",
        existing_type=sa.Integer(), nullable=True,
    )
    op.add_column(
        "laboratory_optocoupler_reports",
        sa.Column("recall_reason", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    bind = op.get_bind()
    invalid = bind.execute(sa.text(
        "SELECT COUNT(*) FROM laboratory_optocoupler_report_notices "
        "WHERE replacement_report_id IS NULL OR replacement_delivery_id IS NULL"
    )).scalar_one()
    if invalid:
        raise RuntimeError(
            "Cannot downgrade while standalone recall notices exist; resolve them before reverting"
        )
    op.drop_column("laboratory_optocoupler_reports", "recall_reason")
    op.alter_column(
        "laboratory_optocoupler_report_notices", "replacement_delivery_id",
        existing_type=sa.Integer(), nullable=False,
    )
    op.alter_column(
        "laboratory_optocoupler_report_notices", "replacement_report_id",
        existing_type=sa.Integer(), nullable=False,
    )
