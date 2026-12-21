"""Merge the calibration-impact and uncertainty migration heads."""

revision = "0088_merge_calibration_and_uncertainty_heads"
down_revision = (
    "0087_uncertainty_effective_degrees_freedom",
    "0087_unique_calibration_impact_assessment",
)
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
