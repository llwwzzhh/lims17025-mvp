"""Allow at most one direct successor for an optocoupler report."""

from alembic import op

revision = "0150_opto_report_single_successor"
down_revision = "0149_reliability_delivery_report_pair_integrity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Do not silently choose a winner if historical data already contains
    # competing revisions from the same predecessor.
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (
                SELECT supersedes_report_id
                FROM laboratory_optocoupler_reports
                WHERE supersedes_report_id IS NOT NULL
                GROUP BY supersedes_report_id
                HAVING COUNT(*) > 1
            ) THEN
                RAISE EXCEPTION 'Optocoupler report history contains multiple direct successors';
            END IF;
        END;
        $$;
    """)
    op.create_unique_constraint(
        "uq_lab_opto_report_single_successor",
        "laboratory_optocoupler_reports",
        ["supersedes_report_id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_lab_opto_report_single_successor",
        "laboratory_optocoupler_reports",
        type_="unique",
    )
