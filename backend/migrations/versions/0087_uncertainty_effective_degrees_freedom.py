"""Store the Welch-Satterthwaite effective degrees of freedom."""
from alembic import op
import sqlalchemy as sa

revision = "0087_uncertainty_effective_degrees_freedom"
down_revision = "0086_calibration_report_restriction_notices"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "measurement_uncertainty_assessments",
        sa.Column("effective_degrees_of_freedom", sa.Float(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("measurement_uncertainty_assessments", "effective_degrees_of_freedom")
