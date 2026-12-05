"""Enforce reliability report and evidence immutability in PostgreSQL."""
from alembic import op

revision = "0146_reliability_database_immutability"
down_revision = "0145_opto_dispute_quality_links"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE FUNCTION reject_laboratory_reliability_history_mutation()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION '% records are immutable; create a controlled revision instead', TG_TABLE_NAME;
            RETURN NULL;
        END;
        $$
    """)
    for table, trigger in (
        ("laboratory_reliability_events", "trg_lab_reliability_events_immutable"),
        ("laboratory_reliability_report_deliveries", "trg_lab_reliability_deliveries_immutable"),
        ("laboratory_reliability_report_artifacts", "trg_lab_reliability_artifacts_immutable"),
    ):
        op.execute(f"""
            CREATE TRIGGER {trigger}
            BEFORE UPDATE OR DELETE ON {table}
            FOR EACH ROW
            EXECUTE FUNCTION reject_laboratory_reliability_history_mutation()
        """)

    op.execute("""
        CREATE FUNCTION guard_laboratory_reliability_report_snapshot()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Reliability report history cannot be deleted; create a controlled revision instead';
            END IF;

            IF OLD.report_code IS DISTINCT FROM NEW.report_code
                OR OLD.version IS DISTINCT FROM NEW.version
                OR OLD.study_id IS DISTINCT FROM NEW.study_id
                OR OLD.content IS DISTINCT FROM NEW.content
                OR OLD.snapshot_sha256 IS DISTINCT FROM NEW.snapshot_sha256
                OR OLD.revision_reason IS DISTINCT FROM NEW.revision_reason
                OR OLD.supersedes_report_id IS DISTINCT FROM NEW.supersedes_report_id
                OR OLD.created_by IS DISTINCT FROM NEW.created_by
                OR OLD.created_at IS DISTINCT FROM NEW.created_at
            THEN
                RAISE EXCEPTION 'Reliability report identity and snapshot are immutable; create a revision instead';
            END IF;

            RETURN NEW;
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER trg_lab_reliability_reports_immutable
        BEFORE UPDATE OR DELETE ON laboratory_reliability_reports
        FOR EACH ROW
        EXECUTE FUNCTION guard_laboratory_reliability_report_snapshot()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_lab_reliability_reports_immutable ON laboratory_reliability_reports")
    op.execute("DROP FUNCTION IF EXISTS guard_laboratory_reliability_report_snapshot()")
    op.execute("DROP TRIGGER IF EXISTS trg_lab_reliability_artifacts_immutable ON laboratory_reliability_report_artifacts")
    op.execute("DROP TRIGGER IF EXISTS trg_lab_reliability_deliveries_immutable ON laboratory_reliability_report_deliveries")
    op.execute("DROP TRIGGER IF EXISTS trg_lab_reliability_events_immutable ON laboratory_reliability_events")
    op.execute("DROP FUNCTION IF EXISTS reject_laboratory_reliability_history_mutation()")
