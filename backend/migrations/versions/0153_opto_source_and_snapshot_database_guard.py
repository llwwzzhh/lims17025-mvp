"""Protect optocoupler source measurements and report snapshots in PostgreSQL."""
from alembic import op

revision = "0153_opto_source_and_snapshot_database_guard"
down_revision = "0152_opto_evidence_database_immutability"
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.execute("""
        CREATE FUNCTION reject_laboratory_optocoupler_test_record_mutation()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'Laboratory optocoupler test records are immutable; record a controlled correction or retest instead';
            RETURN NULL;
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER trg_lab_opto_test_records_immutable
        BEFORE UPDATE OR DELETE ON laboratory_optocoupler_test_records
        FOR EACH ROW EXECUTE FUNCTION reject_laboratory_optocoupler_test_record_mutation()
    """)
    op.execute("""
        CREATE FUNCTION guard_laboratory_optocoupler_report_snapshot()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Laboratory optocoupler report history cannot be deleted; create a controlled revision';
            END IF;
            IF OLD.report_code IS DISTINCT FROM NEW.report_code
                OR OLD.version IS DISTINCT FROM NEW.version
                OR OLD.sample_id IS DISTINCT FROM NEW.sample_id
                OR OLD.product_id IS DISTINCT FROM NEW.product_id
                OR OLD.specification_revision IS DISTINCT FROM NEW.specification_revision
                OR OLD.content IS DISTINCT FROM NEW.content
                OR OLD.revision_reason IS DISTINCT FROM NEW.revision_reason
                OR OLD.supersedes_report_id IS DISTINCT FROM NEW.supersedes_report_id
                OR OLD.created_by IS DISTINCT FROM NEW.created_by
                OR OLD.created_at IS DISTINCT FROM NEW.created_at
            THEN
                RAISE EXCEPTION 'Laboratory optocoupler report identity and snapshot are immutable; create a controlled revision';
            END IF;
            RETURN NEW;
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER trg_lab_opto_reports_snapshot_immutable
        BEFORE UPDATE OR DELETE ON laboratory_optocoupler_reports
        FOR EACH ROW EXECUTE FUNCTION guard_laboratory_optocoupler_report_snapshot()
    """)

def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_lab_opto_reports_snapshot_immutable ON laboratory_optocoupler_reports")
    op.execute("DROP FUNCTION IF EXISTS guard_laboratory_optocoupler_report_snapshot()")
    op.execute("DROP TRIGGER IF EXISTS trg_lab_opto_test_records_immutable ON laboratory_optocoupler_test_records")
    op.execute("DROP FUNCTION IF EXISTS reject_laboratory_optocoupler_test_record_mutation()")
