"""Preserve the verdict exported by the test system for independent comparison."""
from alembic import op
import sqlalchemy as sa

revision = "0053_opto_source_verdict"
down_revision = "0052_opto_measurement_time_basis"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("laboratory_optocoupler_test_records", sa.Column("source_verdict", sa.String(length=20), nullable=True))


def downgrade() -> None:
    op.drop_column("laboratory_optocoupler_test_records", "source_verdict")
