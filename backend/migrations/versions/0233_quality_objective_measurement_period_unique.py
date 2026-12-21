"""Enforce one immutable KPI measurement per objective and reporting period."""

from alembic import op
import sqlalchemy as sa

revision = "0233_quality_objective_measurement_period_unique"
down_revision = "0232_capa_lifecycle_database_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    duplicates = op.get_bind().execute(sa.text("""
        SELECT objective_id, period_label, count(*) AS duplicate_count
          FROM quality_objective_measurements
         GROUP BY objective_id, period_label
        HAVING count(*) > 1
         ORDER BY objective_id, period_label
         LIMIT 20
    """)).mappings().all()
    if duplicates:
        sample = "; ".join(
            f"objective_id={row['objective_id']} period_label={row['period_label']!r} "
            f"count={row['duplicate_count']}"
            for row in duplicates
        )
        raise RuntimeError(
            "Cannot enforce unique KPI measurement periods because historical duplicates "
            f"exist. Reconcile them through a controlled quality-record review first: {sample}"
        )

    op.create_unique_constraint(
        "uq_quality_objective_measurement_period",
        "quality_objective_measurements",
        ["objective_id", "period_label"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_quality_objective_measurement_period",
        "quality_objective_measurements",
        type_="unique",
    )
