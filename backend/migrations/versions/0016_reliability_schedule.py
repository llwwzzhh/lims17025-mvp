"""Add scheduled observation checkpoints to reliability studies."""
from alembic import op
import sqlalchemy as sa

revision = "0016_reliability_schedule"
down_revision = "0015_fa_attachments"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "ic_reliability_studies",
        sa.Column("planned_observation_hours", sa.JSON(), nullable=True),
    )
    op.execute(
        "UPDATE ic_reliability_studies "
        "SET planned_observation_hours = json_build_array(planned_duration_hours)"
    )
    op.alter_column(
        "ic_reliability_studies",
        "planned_observation_hours",
        existing_type=sa.JSON(),
        nullable=False,
    )


def downgrade() -> None:
    op.drop_column("ic_reliability_studies", "planned_observation_hours")
