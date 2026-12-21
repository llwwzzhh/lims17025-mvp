"""Add canonical SHA-256 seals to raw measurement values."""
from alembic import op
import sqlalchemy as sa

revision = "0136_raw_data_values_integrity"
down_revision = "0135_equipment_usage_records"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    columns = {item["name"] for item in sa.inspect(bind).get_columns("raw_data_records")}
    if "values_sha256" not in columns:
        op.add_column("raw_data_records", sa.Column("values_sha256", sa.String(length=64), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    columns = {item["name"] for item in sa.inspect(bind).get_columns("raw_data_records")}
    if "values_sha256" in columns:
        op.drop_column("raw_data_records", "values_sha256")
