"""Link quality nonconformities to failed optocoupler test records."""
from alembic import op
import sqlalchemy as sa

revision = "0008_opto_nonconformities"
down_revision = "0007_opto_retests"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "nonconformities",
        sa.Column("optocoupler_test_record_id", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        "fk_nonconformities_optocoupler_test_record",
        "nonconformities",
        "ic_optocoupler_test_records",
        ["optocoupler_test_record_id"],
        ["id"],
    )
    op.create_index(
        "ix_nonconformities_optocoupler_test_record_id",
        "nonconformities",
        ["optocoupler_test_record_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("ix_nonconformities_optocoupler_test_record_id", table_name="nonconformities")
    op.drop_constraint("fk_nonconformities_optocoupler_test_record", "nonconformities", type_="foreignkey")
    op.drop_column("nonconformities", "optocoupler_test_record_id")
