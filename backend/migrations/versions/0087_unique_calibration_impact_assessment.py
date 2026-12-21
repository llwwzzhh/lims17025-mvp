"""Enforce one impact assessment per adverse calibration event."""
from alembic import op
import sqlalchemy as sa

revision = "0087_unique_calibration_impact_assessment"
down_revision = "0086_calibration_report_restriction_notices"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    duplicates = bind.execute(
        sa.text(
            "SELECT calibration_id, COUNT(*) AS row_count "
            "FROM equipment_calibration_impact_assessments "
            "GROUP BY calibration_id HAVING COUNT(*) > 1"
        )
    ).all()
    if duplicates:
        details = ", ".join(
            f"calibration_id={row.calibration_id} ({row.row_count} rows)"
            for row in duplicates
        )
        raise RuntimeError(
            "Cannot add unique calibration impact assessment constraint; "
            f"resolve existing duplicate assessments first: {details}"
        )

    op.create_unique_constraint(
        "uq_calibration_impact_assessment_calibration",
        "equipment_calibration_impact_assessments",
        ["calibration_id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_calibration_impact_assessment_calibration",
        "equipment_calibration_impact_assessments",
        type_="unique",
    )
