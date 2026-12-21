"""Add before/after value digests to raw data correction history."""
from alembic import op
import sqlalchemy as sa

revision = "0137_data_correction_value_digests"
down_revision = "0136_raw_data_values_integrity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    columns = {item["name"] for item in sa.inspect(bind).get_columns("data_corrections")}
    if "previous_values_sha256" not in columns:
        op.add_column("data_corrections", sa.Column("previous_values_sha256", sa.String(length=64), nullable=True))
    if "corrected_values_sha256" not in columns:
        op.add_column("data_corrections", sa.Column("corrected_values_sha256", sa.String(length=64), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    columns = {item["name"] for item in sa.inspect(bind).get_columns("data_corrections")}
    if "corrected_values_sha256" in columns:
        op.drop_column("data_corrections", "corrected_values_sha256")
    if "previous_values_sha256" in columns:
        op.drop_column("data_corrections", "previous_values_sha256")
