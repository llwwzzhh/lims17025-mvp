"""Enforce optocoupler customer-report evidence immutability in PostgreSQL."""
from alembic import op

revision = "0152_opto_evidence_database_immutability"
down_revision = "0151_external_result_database_immutability"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE FUNCTION reject_laboratory_optocoupler_evidence_mutation()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION '% records are immutable; preserve the original evidence and create a controlled follow-up or revision', TG_TABLE_NAME;
            RETURN NULL;
        END;
        $$
    """)
    for table, trigger in (
        ("laboratory_optocoupler_report_deliveries", "trg_lab_opto_deliveries_immutable"),
        ("laboratory_optocoupler_report_artifacts", "trg_lab_opto_artifacts_immutable"),
        ("laboratory_optocoupler_legacy_snapshot_verifications", "trg_lab_opto_legacy_snapshot_verifications_immutable"),
        ("laboratory_optocoupler_legacy_delivery_artifacts", "trg_lab_opto_legacy_delivery_artifacts_immutable"),
        ("laboratory_optocoupler_report_notices", "trg_lab_opto_notices_immutable"),
        ("laboratory_optocoupler_report_notice_follow_up_events", "trg_lab_opto_notice_followups_immutable"),
        ("laboratory_optocoupler_report_dispute_quality_links", "trg_lab_opto_dispute_quality_links_immutable"),
    ):
        op.execute(f"""
            CREATE TRIGGER {trigger}
            BEFORE UPDATE OR DELETE ON {table}
            FOR EACH ROW
            EXECUTE FUNCTION reject_laboratory_optocoupler_evidence_mutation()
        """)


def downgrade() -> None:
    for table, trigger in (
        ("laboratory_optocoupler_report_dispute_quality_links", "trg_lab_opto_dispute_quality_links_immutable"),
        ("laboratory_optocoupler_report_notice_follow_up_events", "trg_lab_opto_notice_followups_immutable"),
        ("laboratory_optocoupler_report_notices", "trg_lab_opto_notices_immutable"),
        ("laboratory_optocoupler_legacy_delivery_artifacts", "trg_lab_opto_legacy_delivery_artifacts_immutable"),
        ("laboratory_optocoupler_legacy_snapshot_verifications", "trg_lab_opto_legacy_snapshot_verifications_immutable"),
        ("laboratory_optocoupler_report_artifacts", "trg_lab_opto_artifacts_immutable"),
        ("laboratory_optocoupler_report_deliveries", "trg_lab_opto_deliveries_immutable"),
    ):
        op.execute(f"DROP TRIGGER IF EXISTS {trigger} ON {table}")
    op.execute("DROP FUNCTION IF EXISTS reject_laboratory_optocoupler_evidence_mutation()")
