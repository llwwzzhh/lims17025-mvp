"""Add optocoupler failure classification for independent-lab trend analysis."""
from alembic import op
import sqlalchemy as sa

revision = "0044_opto_failure_class"
down_revision = "0043_capa_actions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "laboratory_optocoupler_test_records",
        sa.Column("failure_category", sa.String(length=30), nullable=False, server_default="none"),
    )
    op.create_index(
        "ix_laboratory_optocoupler_test_records_failure_category",
        "laboratory_optocoupler_test_records",
        ["failure_category"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_laboratory_optocoupler_test_records_failure_category",
        table_name="laboratory_optocoupler_test_records",
    )
    op.drop_column("laboratory_optocoupler_test_records", "failure_category")
