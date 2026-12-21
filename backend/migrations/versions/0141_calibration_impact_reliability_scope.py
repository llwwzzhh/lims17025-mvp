"""Persist reliability study and report IDs in calibration impact snapshots."""
from alembic import op
import sqlalchemy as sa

revision = "0141_calibration_impact_reliability_scope"
down_revision = "0140_calibration_impact_usage_snapshot"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    columns = {
        item["name"]
        for item in sa.inspect(bind).get_columns("equipment_calibration_impact_assessments")
    }
    if "candidate_reliability_study_ids" not in columns:
        op.add_column(
            "equipment_calibration_impact_assessments",
            sa.Column(
                "candidate_reliability_study_ids",
                sa.JSON(),
                nullable=False,
                server_default=sa.text("'[]'"),
            ),
        )
    if "affected_reliability_report_ids" not in columns:
        op.add_column(
            "equipment_calibration_impact_assessments",
            sa.Column(
                "affected_reliability_report_ids",
                sa.JSON(),
                nullable=False,
                server_default=sa.text("'[]'"),
            ),
        )


def downgrade() -> None:
    bind = op.get_bind()
    columns = {
        item["name"]
        for item in sa.inspect(bind).get_columns("equipment_calibration_impact_assessments")
    }
    if "affected_reliability_report_ids" in columns:
        op.drop_column("equipment_calibration_impact_assessments", "affected_reliability_report_ids")
    if "candidate_reliability_study_ids" in columns:
        op.drop_column("equipment_calibration_impact_assessments", "candidate_reliability_study_ids")
