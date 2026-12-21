"""Add immutable reliability report revision lineage."""
from alembic import op
import sqlalchemy as sa

revision = "0018_rel_report_revisions"
down_revision = "0017_reliability_reports"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("ic_reliability_reports", sa.Column("revision_reason", sa.String(length=2000), nullable=True))
    op.add_column("ic_reliability_reports", sa.Column("supersedes_report_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_ic_reliability_reports_supersedes_report_id",
        "ic_reliability_reports", "ic_reliability_reports",
        ["supersedes_report_id"], ["id"],
    )


def downgrade() -> None:
    # Older installations may have schema drift and lack this optional self-FK.
    op.execute("ALTER TABLE ic_reliability_reports DROP CONSTRAINT IF EXISTS fk_ic_reliability_reports_supersedes_report_id")
    op.drop_column("ic_reliability_reports", "supersedes_report_id")
    op.drop_column("ic_reliability_reports", "revision_reason")
