"""Track provenance of measurement timestamps on imported laboratory observations."""
from alembic import op
import sqlalchemy as sa

revision = "0052_opto_measurement_time_basis"
down_revision = "0051_opto_import_source_row"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "laboratory_optocoupler_test_records",
        sa.Column("measurement_time_basis", sa.String(length=30), nullable=False, server_default="manual_entry"),
    )


def downgrade() -> None:
    op.drop_column("laboratory_optocoupler_test_records", "measurement_time_basis")
