"""Link reliability nonconformities to their triggering observation."""

from alembic import op
import sqlalchemy as sa

revision = "0013_reliability_nc_link"
down_revision = "0012_opto_reports"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "nonconformities",
        sa.Column("reliability_observation_id", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        "fk_nonconformities_reliability_observation_id",
        "nonconformities",
        "ic_reliability_observations",
        ["reliability_observation_id"],
        ["id"],
    )
    op.create_index(
        "ix_nonconformities_reliability_observation_id",
        "nonconformities",
        ["reliability_observation_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_nonconformities_reliability_observation_id",
        table_name="nonconformities",
    )
    op.drop_constraint(
        "fk_nonconformities_reliability_observation_id",
        "nonconformities",
        type_="foreignkey",
    )
    op.drop_column("nonconformities", "reliability_observation_id")
