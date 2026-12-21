"""Add controlled retest linkage for customer-sample laboratory measurements."""
from alembic import op
import sqlalchemy as sa

revision = "0057_laboratory_opto_retests"
down_revision = "0056_opto_import_template_link"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("laboratory_optocoupler_import_batches", sa.Column("retest_of_record_id", sa.Integer(), nullable=True))
    op.add_column("laboratory_optocoupler_import_batches", sa.Column("retest_reason", sa.String(length=1000), nullable=True))
    op.create_foreign_key(
        "fk_lab_opto_import_batch_retest_target",
        "laboratory_optocoupler_import_batches", "laboratory_optocoupler_test_records",
        ["retest_of_record_id"], ["id"],
    )
    op.create_index(
        "ix_laboratory_optocoupler_import_batches_retest_of_record_id",
        "laboratory_optocoupler_import_batches", ["retest_of_record_id"],
    )
    op.create_table(
        "laboratory_optocoupler_retests",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("original_test_record_id", sa.Integer(), sa.ForeignKey("laboratory_optocoupler_test_records.id"), nullable=False),
        sa.Column("retest_test_record_id", sa.Integer(), sa.ForeignKey("laboratory_optocoupler_test_records.id"), nullable=False),
        sa.Column("reason", sa.String(length=1000), nullable=False),
        sa.Column("initiated_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("retest_test_record_id", name="uq_lab_opto_retest_record"),
    )
    op.create_index("ix_lab_opto_retest_original", "laboratory_optocoupler_retests", ["original_test_record_id"])
    op.create_index("ix_laboratory_optocoupler_retests_original_test_record_id", "laboratory_optocoupler_retests", ["original_test_record_id"])
    op.create_index("ix_laboratory_optocoupler_retests_retest_test_record_id", "laboratory_optocoupler_retests", ["retest_test_record_id"])


def downgrade() -> None:
    op.drop_index("ix_laboratory_optocoupler_retests_retest_test_record_id", table_name="laboratory_optocoupler_retests")
    op.drop_index("ix_laboratory_optocoupler_retests_original_test_record_id", table_name="laboratory_optocoupler_retests")
    op.drop_index("ix_lab_opto_retest_original", table_name="laboratory_optocoupler_retests")
    op.drop_table("laboratory_optocoupler_retests")
    op.drop_index("ix_laboratory_optocoupler_import_batches_retest_of_record_id", table_name="laboratory_optocoupler_import_batches")
    # Some deployed schemas may lack this optional FK due to historical drift.
    # IF EXISTS keeps downgrade safe while the following column removal remains deterministic.
    op.execute("ALTER TABLE laboratory_optocoupler_import_batches DROP CONSTRAINT IF EXISTS fk_lab_opto_import_batch_retest_target")
    op.drop_column("laboratory_optocoupler_import_batches", "retest_reason")
    op.drop_column("laboratory_optocoupler_import_batches", "retest_of_record_id")
