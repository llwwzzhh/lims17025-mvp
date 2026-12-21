"""Enforce sample retention revision and open disposition uniqueness."""
from alembic import op
import sqlalchemy as sa

revision = "0089_sample_workflow_uniqueness"
down_revision = "0088_merge_calibration_and_uncertainty_heads"
branch_labels = None
depends_on = None

OPEN_DISPOSITION = "status IN ('requested', 'approved')"


def upgrade() -> None:
    bind = op.get_bind()
    duplicate_revisions = bind.execute(sa.text(
        "SELECT sample_id, COALESCE(aliquot_id, 0) AS target_id, revision, COUNT(*) AS row_count "
        "FROM sample_retention_plans "
        "GROUP BY sample_id, COALESCE(aliquot_id, 0), revision HAVING COUNT(*) > 1"
    )).all()
    if duplicate_revisions:
        details = ", ".join(
            f"sample_id={row.sample_id}, target={row.target_id}, revision={row.revision} ({row.row_count} rows)"
            for row in duplicate_revisions
        )
        raise RuntimeError(
            "Cannot enforce sample retention revision uniqueness; "
            f"reconcile duplicate historical revisions first: {details}"
        )

    duplicate_open = bind.execute(sa.text(
        "SELECT sample_id, COALESCE(aliquot_id, 0) AS target_id, COUNT(*) AS row_count "
        "FROM sample_dispositions WHERE " + OPEN_DISPOSITION + " "
        "GROUP BY sample_id, COALESCE(aliquot_id, 0) HAVING COUNT(*) > 1"
    )).all()
    if duplicate_open:
        details = ", ".join(
            f"sample_id={row.sample_id}, target={row.target_id} ({row.row_count} rows)"
            for row in duplicate_open
        )
        raise RuntimeError(
            "Cannot enforce one open disposition per sample target; "
            f"resolve duplicate open requests first: {details}"
        )

    op.create_index(
        "uq_sample_retention_plan_target_revision",
        "sample_retention_plans",
        ["sample_id", sa.text("COALESCE(aliquot_id, 0)"), "revision"],
        unique=True,
    )
    for status, index_name in (
        ("active", "uq_sample_retention_plan_active_target"),
        ("draft", "uq_sample_retention_plan_draft_target"),
    ):
        duplicates = bind.execute(sa.text(
            "SELECT sample_id, COALESCE(aliquot_id, 0) AS target_id, COUNT(*) AS row_count "
            "FROM sample_retention_plans WHERE status = :status "
            "GROUP BY sample_id, COALESCE(aliquot_id, 0) HAVING COUNT(*) > 1"
        ), {"status": status}).all()
        if duplicates:
            details = ", ".join(
                f"sample_id={row.sample_id}, target={row.target_id} ({row.row_count} rows)"
                for row in duplicates
            )
            raise RuntimeError(
                f"Cannot enforce one {status} retention plan per target; "
                f"reconcile duplicates first: {details}"
            )
        op.create_index(
            index_name,
            "sample_retention_plans",
            ["sample_id", sa.text("COALESCE(aliquot_id, 0)")],
            unique=True,
            sqlite_where=sa.text(f"status = '{status}'"),
            postgresql_where=sa.text(f"status = '{status}'"),
        )

    op.create_index(
        "uq_sample_disposition_open_target",
        "sample_dispositions",
        ["sample_id", sa.text("COALESCE(aliquot_id, 0)")],
        unique=True,
        sqlite_where=sa.text(OPEN_DISPOSITION),
        postgresql_where=sa.text(OPEN_DISPOSITION),
    )


def downgrade() -> None:
    op.drop_index("uq_sample_disposition_open_target", table_name="sample_dispositions")
    op.drop_index("uq_sample_retention_plan_draft_target", table_name="sample_retention_plans")
    op.drop_index("uq_sample_retention_plan_active_target", table_name="sample_retention_plans")
    op.drop_index("uq_sample_retention_plan_target_revision", table_name="sample_retention_plans")
