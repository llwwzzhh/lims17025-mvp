"""Link imported observations to their original test-system export batch."""
from alembic import op
import sqlalchemy as sa

revision = "0050_opto_import_record_link"
down_revision = "0049_opto_import_batches"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "laboratory_optocoupler_test_records",
        sa.Column("import_batch_id", sa.Integer(), sa.ForeignKey("laboratory_optocoupler_import_batches.id"), nullable=True),
    )
    op.create_index("ix_laboratory_optocoupler_test_records_import_batch_id", "laboratory_optocoupler_test_records", ["import_batch_id"])


def downgrade() -> None:
    op.drop_index("ix_laboratory_optocoupler_test_records_import_batch_id", table_name="laboratory_optocoupler_test_records")
    op.drop_column("laboratory_optocoupler_test_records", "import_batch_id")
