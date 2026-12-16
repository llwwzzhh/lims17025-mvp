"""Assert the existing database-enforced one-to-one retest lineage."""
from alembic import op
import sqlalchemy as sa

revision = "0226_opto_retest_original_unique"
down_revision = "0225_ptilc_items_and_samples"
branch_labels = None
depends_on = None

CONSTRAINT_NAME = "uq_lab_opto_retest_single_followup"


def upgrade() -> None:
    constraints = sa.inspect(op.get_bind()).get_unique_constraints(
        "laboratory_optocoupler_retests"
    )
    if not any(
        item.get("name") == CONSTRAINT_NAME
        and item.get("column_names") == ["original_test_record_id"]
        for item in constraints
    ):
        raise RuntimeError(
            "The optocoupler retest table is missing its required one-follow-up-per-original unique constraint"
        )


def downgrade() -> None:
    # The uniqueness rule belongs to migration 0201 and must remain in place.
    pass
