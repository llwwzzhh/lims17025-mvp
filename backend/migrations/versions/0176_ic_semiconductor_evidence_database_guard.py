"""Enforce append-only IC reliability, electrical, package and FA evidence."""

from alembic import op

revision = "0176_ic_semiconductor_evidence_database_guard"
down_revision = "0175_ic_semiconductor_report_database_guard"
branch_labels = None
depends_on = None

TABLES = (
    ("ic_reliability_observations", "trg_ic_reliability_observations_immutable"),
    ("ic_electrical_measurements", "trg_ic_electrical_measurements_immutable"),
    ("ic_package_inspections", "trg_ic_package_inspections_immutable"),
    ("ic_failure_analysis_events", "trg_ic_failure_analysis_events_immutable"),
    ("ic_failure_analysis_evidence", "trg_ic_failure_analysis_evidence_immutable"),
    ("ic_failure_analysis_attachments", "trg_ic_failure_analysis_attachments_immutable"),
)


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION reject_ic_semiconductor_evidence_mutation()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION '% evidence is append-only; preserve the original record and create a controlled follow-up', TG_TABLE_NAME;
        END;
        $$;
    """)
    for table, trigger in TABLES:
        op.execute(f"""
            CREATE TRIGGER {trigger}
            BEFORE UPDATE OR DELETE ON {table}
            FOR EACH ROW
            EXECUTE FUNCTION reject_ic_semiconductor_evidence_mutation()
        """)


def downgrade() -> None:
    for table, trigger in reversed(TABLES):
        op.execute(f"DROP TRIGGER IF EXISTS {trigger} ON {table}")
    op.execute("DROP FUNCTION IF EXISTS reject_ic_semiconductor_evidence_mutation()")
