"""Add controlled manual test coverage requirements to optocoupler specifications."""
from alembic import op
import sqlalchemy as sa

revision = "0011_opto_sampling_plan"
down_revision = "0010_ic_lot_quality_release"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "ic_optocoupler_specifications",
        sa.Column("required_test_parameters", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
    )
    op.add_column(
        "ic_optocoupler_specifications",
        sa.Column("required_sample_quantity", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_column("ic_optocoupler_specifications", "required_sample_quantity")
    op.drop_column("ic_optocoupler_specifications", "required_test_parameters")
