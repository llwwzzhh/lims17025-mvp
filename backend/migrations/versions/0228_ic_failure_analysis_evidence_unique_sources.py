"""Prevent duplicate source evidence links within an IC failure-analysis case."""

from alembic import op
import sqlalchemy as sa

revision = "0228_ic_failure_analysis_evidence_unique_sources"
down_revision = "0227_lab_reliability_observation_source_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # The API serializes evidence changes by locking the parent FA case. These
    # partial unique indexes also protect the invariant for direct SQL writers,
    # alternate services, and future code paths that bypass the API.
    source_columns = (
        "document_version_id",
        "raw_data_record_id",
        "reliability_observation_id",
        "electrical_measurement_id",
        "package_inspection_id",
    )
    bind = op.get_bind()
    for column in source_columns:
        # Fail with an actionable migration error rather than relying on the
        # database's generic duplicate-key message if legacy rows violate the
        # invariant before this guard is installed.
        duplicate_exists = bind.execute(sa.text(f"""
            SELECT EXISTS (
                SELECT 1
                  FROM ic_failure_analysis_evidence
                 WHERE {column} IS NOT NULL
                 GROUP BY case_id, {column}
                HAVING count(*) > 1
            )
        """)).scalar()
        if duplicate_exists:
            raise RuntimeError(
                "Cannot install FA evidence uniqueness guard: duplicate "
                f"case/source pairs exist for {column}; reconcile legacy "
                "evidence without deleting audit history"
            )
        op.create_index(
            f"uq_ic_fa_evidence_case_{column}",
            "ic_failure_analysis_evidence",
            ["case_id", column],
            unique=True,
            postgresql_where=sa.text(f"{column} IS NOT NULL"),
        )


def downgrade() -> None:
    for column in (
        "package_inspection_id",
        "electrical_measurement_id",
        "reliability_observation_id",
        "raw_data_record_id",
        "document_version_id",
    ):
        op.drop_index(
            f"uq_ic_fa_evidence_case_{column}",
            table_name="ic_failure_analysis_evidence",
        )
