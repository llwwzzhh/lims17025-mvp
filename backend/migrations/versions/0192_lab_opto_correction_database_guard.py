"""Enforce customer-result correction source links and independent review in PostgreSQL."""

from alembic import op

revision = "0192_lab_opto_correction_database_guard"
down_revision = "0191_lab_opto_report_source_delivery_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_lab_opto_correction_insert()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            report_row RECORD;
            complaint_row RECORD;
            record_row RECORD;
            snapshot_row JSONB;
            expected_previous JSONB;
        BEGIN
            SELECT id, sample_id, status, content, created_by,
                   technical_reviewed_by, approved_by
              INTO report_row
              FROM laboratory_optocoupler_reports
             WHERE id = NEW.report_id
             FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'Correction source report does not exist';
            END IF;

            SELECT id, customer_id, sample_id, laboratory_report_id, status,
                   created_by, assigned_to, response_reviewed_by
              INTO complaint_row
              FROM laboratory_complaints
             WHERE id = NEW.complaint_id
             FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'Correction complaint does not exist';
            END IF;

            SELECT id, sample_id INTO record_row
              FROM laboratory_optocoupler_test_records
             WHERE id = NEW.test_record_id
             FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'Correction source measurement does not exist';
            END IF;

            IF report_row.status <> 'approved'
               OR complaint_row.laboratory_report_id <> report_row.id
               OR complaint_row.sample_id <> report_row.sample_id
               OR complaint_row.status NOT IN ('response_approved', 'response_sent', 'closed')
               OR complaint_row.customer_id::text IS DISTINCT FROM report_row.content::jsonb->'customer'->>'id'
               OR record_row.sample_id <> report_row.sample_id
               OR NOT EXISTS (
                    SELECT 1
                      FROM laboratory_optocoupler_report_deliveries delivery
                      JOIN laboratory_optocoupler_report_artifacts artifact
                        ON artifact.delivery_id = delivery.id
                       AND artifact.report_id = delivery.report_id
                     WHERE delivery.report_id = report_row.id
               ) THEN
                RAISE EXCEPTION 'Correction requires a delivered approved report and a completed complaint linked to the same customer and sample';
            END IF;

            SELECT value INTO snapshot_row
              FROM jsonb_array_elements(report_row.content::jsonb->'observations') AS observations(value)
             WHERE value->>'record_id' = NEW.test_record_id::text;

            IF snapshot_row IS NULL THEN
                RAISE EXCEPTION 'Correction source measurement is not present in the approved report snapshot';
            END IF;

            expected_previous := jsonb_build_object(
                'measured_value', snapshot_row->'measured_value',
                'verdict', snapshot_row->'verdict'
            );

            IF NEW.status <> 'pending'
               OR NEW.requested_by IS NULL
               OR NEW.requested_at IS NULL
               OR NULLIF(BTRIM(NEW.reason), '') IS NULL
               OR length(btrim(NEW.reason)) < 5
               OR NULLIF(BTRIM(NEW.evidence_reference), '') IS NULL
               OR NEW.previous_values::jsonb IS DISTINCT FROM expected_previous
               OR jsonb_typeof(NEW.corrected_values::jsonb) <> 'object'
               OR jsonb_typeof(NEW.corrected_values::jsonb->'measured_value') <> 'number'
               OR (NEW.corrected_values::jsonb->>'measured_value')::numeric
                    = (snapshot_row->>'measured_value')::numeric
               OR NEW.reviewed_by IS NOT NULL
               OR NEW.reviewed_at IS NOT NULL
               OR NEW.review_notes IS NOT NULL THEN
                RAISE EXCEPTION 'Correction request must preserve the exact original value and contain a distinct finite proposed value and source evidence';
            END IF;

            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_lab_opto_correction_insert_guard
        BEFORE INSERT ON laboratory_optocoupler_data_corrections
        FOR EACH ROW
        EXECUTE FUNCTION guard_lab_opto_correction_insert()
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_lab_opto_correction_lifecycle()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            complaint_row RECORD;
            report_row RECORD;
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Customer result correction evidence cannot be deleted';
            END IF;

            IF (to_jsonb(OLD) - ARRAY['status', 'reviewed_by', 'reviewed_at', 'review_notes'])
               IS DISTINCT FROM
               (to_jsonb(NEW) - ARRAY['status', 'reviewed_by', 'reviewed_at', 'review_notes']) THEN
                RAISE EXCEPTION 'Customer result correction source identity and proposal are immutable';
            END IF;

            IF OLD.status <> 'pending' OR NEW.status NOT IN ('approved', 'rejected')
               OR OLD.reviewed_by IS NOT NULL OR OLD.reviewed_at IS NOT NULL
               OR OLD.review_notes IS NOT NULL
               OR NEW.reviewed_by IS NULL OR NEW.reviewed_at IS NULL
               OR NEW.reviewed_by = NEW.requested_by
               OR NULLIF(BTRIM(NEW.review_notes), '') IS NULL
               OR length(btrim(NEW.review_notes)) < 3 THEN
                RAISE EXCEPTION 'Correction review must be a one-time pending decision with an independent reviewer, timestamp and reasoned notes';
            END IF;

            SELECT id, customer_id, sample_id, laboratory_report_id, status,
                   created_by, assigned_to, response_reviewed_by
              INTO complaint_row
              FROM laboratory_complaints
             WHERE id = NEW.complaint_id
             FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'Correction complaint no longer exists';
            END IF;

            SELECT id, sample_id, status, created_by, technical_reviewed_by, approved_by
              INTO report_row
              FROM laboratory_optocoupler_reports
             WHERE id = NEW.report_id
             FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'Correction source report no longer exists';
            END IF;

            IF complaint_row.status NOT IN ('response_approved', 'response_sent', 'closed')
               OR complaint_row.laboratory_report_id <> report_row.id
               OR complaint_row.sample_id <> report_row.sample_id
               OR complaint_row.customer_id::text IS DISTINCT FROM (
                    SELECT content::jsonb->'customer'->>'id'
                      FROM laboratory_optocoupler_reports WHERE id = report_row.id
               )
               OR report_row.status <> 'approved'
               OR NEW.reviewed_by IN (
                    complaint_row.created_by,
                    complaint_row.assigned_to,
                    complaint_row.response_reviewed_by,
                    report_row.created_by,
                    report_row.technical_reviewed_by,
                    report_row.approved_by
               ) THEN
                RAISE EXCEPTION 'Correction reviewer must be independent of the complaint team and original report author, reviewer and approver';
            END IF;

            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_lab_opto_correction_lifecycle_guard
        BEFORE UPDATE OR DELETE ON laboratory_optocoupler_data_corrections
        FOR EACH ROW
        EXECUTE FUNCTION guard_lab_opto_correction_lifecycle()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_lab_opto_correction_lifecycle_guard ON laboratory_optocoupler_data_corrections")
    op.execute("DROP FUNCTION IF EXISTS guard_lab_opto_correction_lifecycle()")
    op.execute("DROP TRIGGER IF EXISTS trg_lab_opto_correction_insert_guard ON laboratory_optocoupler_data_corrections")
    op.execute("DROP FUNCTION IF EXISTS guard_lab_opto_correction_insert()")
