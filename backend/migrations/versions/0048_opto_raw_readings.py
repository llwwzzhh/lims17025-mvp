"""Persist manually transcribed raw readings for optocoupler observations."""
from alembic import op
import sqlalchemy as sa

revision = "0048_opto_raw_readings"
down_revision = "0047_cal_impact_report_actions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "laboratory_optocoupler_test_records",
        sa.Column("raw_readings", sa.JSON(), nullable=False, server_default="[]"),
    )


def downgrade() -> None:
    op.drop_column("laboratory_optocoupler_test_records", "raw_readings")
