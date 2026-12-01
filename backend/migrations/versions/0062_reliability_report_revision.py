"""Add predecessor links for controlled reliability report revisions."""
from alembic import op
import sqlalchemy as sa

revision = "0062_lab_rel_revision"
down_revision = "0061_lab_rel_delivery"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("laboratory_reliability_reports", sa.Column("supersedes_report_id", sa.Integer(), nullable=True))
    op.create_foreign_key("fk_lab_rel_report_supersedes", "laboratory_reliability_reports", "laboratory_reliability_reports", ["supersedes_report_id"], ["id"])
    op.create_index("ix_laboratory_reliability_reports_supersedes_report_id", "laboratory_reliability_reports", ["supersedes_report_id"])


def downgrade() -> None:
    op.drop_index("ix_laboratory_reliability_reports_supersedes_report_id", table_name="laboratory_reliability_reports")
    op.drop_constraint("fk_lab_rel_report_supersedes", "laboratory_reliability_reports", type_="foreignkey")
    op.drop_column("laboratory_reliability_reports", "supersedes_report_id")
