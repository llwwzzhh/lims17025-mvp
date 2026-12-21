"""Allow stable report codes across immutable report revisions."""

from alembic import op
import sqlalchemy as sa

revision = "0107_report_code_version_unique"
down_revision = "0106_personnel_authorization_restrict_delete"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    unique_constraints = inspector.get_unique_constraints("reports")
    has_version_constraint = any(
        item.get("name") == "uq_reports_report_code_version"
        or item.get("column_names") == ["report_code", "version"]
        for item in unique_constraints
    )
    indexes = {item["name"]: item for item in inspector.get_indexes("reports")}
    if "ix_reports_report_code" in indexes:
        op.drop_index("ix_reports_report_code", table_name="reports")
    if not has_version_constraint:
        op.create_unique_constraint(
            "uq_reports_report_code_version",
            "reports",
            ["report_code", "version"],
        )


def downgrade() -> None:
    bind = op.get_bind()
    duplicate = bind.execute(sa.text(
        "SELECT report_code FROM reports GROUP BY report_code HAVING COUNT(*) > 1 LIMIT 1"
    )).first()
    if duplicate is not None:
        raise RuntimeError(
            "Cannot restore globally unique report_code while report revisions exist"
        )
    inspector = sa.inspect(bind)
    unique_constraints = inspector.get_unique_constraints("reports")
    has_version_constraint = any(
        item.get("name") == "uq_reports_report_code_version"
        or item.get("column_names") == ["report_code", "version"]
        for item in unique_constraints
    )
    if has_version_constraint:
        op.drop_constraint("uq_reports_report_code_version", "reports", type_="unique")
    indexes = {item["name"] for item in sa.inspect(op.get_bind()).get_indexes("reports")}
    if "ix_reports_report_code" not in indexes:
        op.create_index("ix_reports_report_code", "reports", ["report_code"], unique=True)
