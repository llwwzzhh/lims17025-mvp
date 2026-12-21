"""Require documented effectiveness verification before FA closure."""

from alembic import op
import sqlalchemy as sa

revision = "0161_fa_effectiveness_verification"
down_revision = "0160_personnel_evidence_database_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "ic_failure_analysis_cases",
        sa.Column("effectiveness_verification", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("ic_failure_analysis_cases", "effectiveness_verification")
