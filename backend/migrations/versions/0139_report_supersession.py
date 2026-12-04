"""Track superseded generic report versions after controlled revision approval."""
from alembic import op
import sqlalchemy as sa

revision = "0139_report_supersession"
down_revision = "0138_data_correction_review"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    columns = {item["name"] for item in sa.inspect(bind).get_columns("reports")}
    if "superseded_by_report_id" not in columns:
        op.add_column(
            "reports",
            sa.Column("superseded_by_report_id", sa.Integer(), nullable=True),
        )
    foreign_keys = sa.inspect(bind).get_foreign_keys("reports")
    if not any(
        item.get("constrained_columns") == ["superseded_by_report_id"]
        and item.get("referred_table") == "reports"
        for item in foreign_keys
    ):
        op.create_foreign_key(
            "fk_reports_superseded_by_report_id",
            "reports", "reports",
            ["superseded_by_report_id"], ["id"],
            ondelete="RESTRICT",
        )
    indexes = {item["name"] for item in sa.inspect(bind).get_indexes("reports")}
    if "ix_reports_superseded_by_report_id" not in indexes:
        op.create_index(
            "ix_reports_superseded_by_report_id",
            "reports", ["superseded_by_report_id"], unique=False,
        )


def downgrade() -> None:
    bind = op.get_bind()
    indexes = {item["name"] for item in sa.inspect(bind).get_indexes("reports")}
    if "ix_reports_superseded_by_report_id" in indexes:
        op.drop_index("ix_reports_superseded_by_report_id", table_name="reports")
    foreign_keys = sa.inspect(bind).get_foreign_keys("reports")
    for item in foreign_keys:
        if item.get("constrained_columns") == ["superseded_by_report_id"] and item.get("name"):
            op.drop_constraint(item["name"], "reports", type_="foreignkey")
    columns = {item["name"] for item in sa.inspect(bind).get_columns("reports")}
    if "superseded_by_report_id" in columns:
        op.drop_column("reports", "superseded_by_report_id")
