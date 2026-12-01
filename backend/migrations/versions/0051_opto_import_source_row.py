"""Store source spreadsheet row numbers for imported test observations."""
from alembic import op
import sqlalchemy as sa

revision = "0051_opto_import_source_row"
down_revision = "0050_opto_import_record_link"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("laboratory_optocoupler_test_records", sa.Column("source_file_row", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("laboratory_optocoupler_test_records", "source_file_row")
