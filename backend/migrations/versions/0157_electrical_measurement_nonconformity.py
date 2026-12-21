"""Link semiconductor electrical failures to quality nonconformities."""

from alembic import op
import sqlalchemy as sa

revision = "0157_electrical_measurement_nonconformity"
down_revision = "0156_opto_notice_escalation_events"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "nonconformities",
        sa.Column("electrical_measurement_id", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        "fk_nonconformities_electrical_measurement_id",
        "nonconformities",
        "ic_electrical_measurements",
        ["electrical_measurement_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_nonconformities_ic_electrical_measurement_id",
        "nonconformities",
        ["electrical_measurement_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_nonconformities_ic_electrical_measurement_id",
        table_name="nonconformities",
    )
    op.drop_constraint(
        "fk_nonconformities_electrical_measurement_id",
        "nonconformities",
        type_="foreignkey",
    )
    op.drop_column("nonconformities", "electrical_measurement_id")
