"""Bind reliability artifacts and notices to the report owned by each delivery."""

from alembic import op

revision = "0149_reliability_delivery_report_pair_integrity"
down_revision = "0148_reliability_report_single_successor"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Fail safely rather than silently blessing historical cross-report links.
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1
                FROM laboratory_reliability_report_artifacts a
                JOIN laboratory_reliability_report_deliveries d ON d.id = a.delivery_id
                WHERE a.report_id <> d.report_id
            ) THEN
                RAISE EXCEPTION 'Reliability artifact delivery/report mismatch exists';
            END IF;
            IF EXISTS (
                SELECT 1
                FROM laboratory_reliability_report_notices n
                JOIN laboratory_reliability_report_deliveries d ON d.id = n.original_delivery_id
                WHERE n.original_report_id <> d.report_id
            ) THEN
                RAISE EXCEPTION 'Reliability notice original delivery/report mismatch exists';
            END IF;
            IF EXISTS (
                SELECT 1
                FROM laboratory_reliability_report_notices n
                JOIN laboratory_reliability_report_deliveries d ON d.id = n.replacement_delivery_id
                WHERE n.replacement_report_id <> d.report_id
            ) THEN
                RAISE EXCEPTION 'Reliability notice replacement delivery/report mismatch exists';
            END IF;
        END;
        $$;
    """)
    op.create_unique_constraint(
        "uq_lab_rel_delivery_id_report",
        "laboratory_reliability_report_deliveries",
        ["id", "report_id"],
    )
    op.create_foreign_key(
        "fk_lab_rel_artifact_delivery_report",
        "laboratory_reliability_report_artifacts",
        "laboratory_reliability_report_deliveries",
        ["delivery_id", "report_id"],
        ["id", "report_id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_lab_rel_notice_original_delivery_report",
        "laboratory_reliability_report_notices",
        "laboratory_reliability_report_deliveries",
        ["original_delivery_id", "original_report_id"],
        ["id", "report_id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_lab_rel_notice_replacement_delivery_report",
        "laboratory_reliability_report_notices",
        "laboratory_reliability_report_deliveries",
        ["replacement_delivery_id", "replacement_report_id"],
        ["id", "report_id"],
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_lab_rel_notice_replacement_delivery_report",
        "laboratory_reliability_report_notices",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_lab_rel_notice_original_delivery_report",
        "laboratory_reliability_report_notices",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_lab_rel_artifact_delivery_report",
        "laboratory_reliability_report_artifacts",
        type_="foreignkey",
    )
    op.drop_constraint(
        "uq_lab_rel_delivery_id_report",
        "laboratory_reliability_report_deliveries",
        type_="unique",
    )
