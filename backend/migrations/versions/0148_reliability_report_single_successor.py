"""Enforce a single successor in each reliability report revision chain."""

from alembic import op

revision = "0148_reliability_report_single_successor"
down_revision = "0147_reliability_notice_database_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_lab_reliability_report_single_successor",
        "laboratory_reliability_reports",
        ["supersedes_report_id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_lab_reliability_report_single_successor",
        "laboratory_reliability_reports",
        type_="unique",
    )
