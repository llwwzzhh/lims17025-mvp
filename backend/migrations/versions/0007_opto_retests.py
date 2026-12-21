"""Add immutable optocoupler retest linkage records."""
from alembic import op
import sqlalchemy as sa

revision = "0007_opto_retests"
down_revision = "0006_optocoupler"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ic_optocoupler_retests",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("original_test_record_id", sa.Integer(), sa.ForeignKey("ic_optocoupler_test_records.id"), nullable=False),
        sa.Column("retest_test_record_id", sa.Integer(), sa.ForeignKey("ic_optocoupler_test_records.id"), nullable=False),
        sa.Column("reason", sa.String(1000), nullable=False),
        sa.Column("initiated_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("retest_test_record_id", name="uq_ic_opto_retest_record"),
    )
    op.create_index("ix_ic_optocoupler_retests_original_test_record_id", "ic_optocoupler_retests", ["original_test_record_id"])
    op.create_index("ix_ic_optocoupler_retests_retest_test_record_id", "ic_optocoupler_retests", ["retest_test_record_id"])


def downgrade() -> None:
    op.drop_index("ix_ic_optocoupler_retests_retest_test_record_id", table_name="ic_optocoupler_retests")
    op.drop_index("ix_ic_optocoupler_retests_original_test_record_id", table_name="ic_optocoupler_retests")
    op.drop_table("ic_optocoupler_retests")
