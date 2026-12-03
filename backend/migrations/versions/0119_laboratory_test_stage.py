"""Persist laboratory test stage for capability-scope traceability."""
from alembic import op
import sqlalchemy as sa

revision = "0119_laboratory_test_stage"
down_revision = "0118_external_result_files"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    columns = {item["name"] for item in sa.inspect(bind).get_columns("laboratory_optocoupler_test_records")}
    if "test_stage" not in columns:
        op.add_column(
            "laboratory_optocoupler_test_records",
            sa.Column("test_stage", sa.String(length=30), nullable=False, server_default="other"),
        )
        op.create_index(
            "ix_laboratory_optocoupler_test_records_test_stage",
            "laboratory_optocoupler_test_records", ["test_stage"],
        )


def downgrade() -> None:
    op.drop_index("ix_laboratory_optocoupler_test_records_test_stage", table_name="laboratory_optocoupler_test_records")
    op.drop_column("laboratory_optocoupler_test_records", "test_stage")
