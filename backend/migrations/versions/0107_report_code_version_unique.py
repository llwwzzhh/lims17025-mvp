"""Allow stable report codes across immutable report revisions."""

from alembic import op
import sqlalchemy as sa

revision = "0107_report_code_version_unique"
down_revision = "0106_personnel_authorization_restrict_delete"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_index("ix_reports_report_code", table_name="reports")
    op.create_unique_constraint(
        "uq_reports_report_code_version",
        "reports",
        ["report_code", "version"],
    )


def downgrade() -> None:
    duplicate = op.get_bind().execute(sa.text(
        "SELECT report_code FROM reports GROUP BY report_code HAVING COUNT(*) > 1 LIMIT 1"
    )).first()
    if duplicate is not None:
        raise RuntimeError(
            "Cannot restore globally unique report_code while report revisions exist"
        )
    op.drop_constraint("uq_reports_report_code_version", "reports", type_="unique")
    op.create_index("ix_reports_report_code", "reports", ["report_code"], unique=True)
