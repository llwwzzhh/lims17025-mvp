"""Enforce one direct retest per original failed measurement."""
from alembic import op
import sqlalchemy as sa

revision = "0226_opto_retest_original_unique"
down_revision = "0225_ptilc_items_and_samples"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    duplicates = bind.execute(sa.text("""
        SELECT original_test_record_id, COUNT(*) AS relationship_count
        FROM laboratory_optocoupler_retests
        GROUP BY original_test_record_id
        HAVING COUNT(*) > 1
        LIMIT 1
    """)).first()
    if duplicates is not None:
        raise RuntimeError(
            "Cannot enforce one direct retest per original result: "
            f"record {duplicates.original_test_record_id} already has "
            f"{duplicates.relationship_count} retest links; reconcile legacy branches first."
        )
    op.create_unique_constraint(
        "uq_lab_opto_retest_original",
        "laboratory_optocoupler_retests",
        ["original_test_record_id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_lab_opto_retest_original",
        "laboratory_optocoupler_retests",
        type_="unique",
    )
