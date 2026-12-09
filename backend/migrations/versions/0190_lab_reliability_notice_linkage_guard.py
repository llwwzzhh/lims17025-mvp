"""Validate reliability report supersession notice linkage and replacement delivery recipient."""

from alembic import op

revision = "0190_lab_reliability_notice_linkage_guard"
down_revision = "0189_lab_reliability_delivery_insert_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_lab_reliability_report_notice_linkage()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            original_report RECORD;
            replacement_report RECORD;
            original_delivery RECORD;
            replacement_delivery RECORD;
        BEGIN
            IF TG_OP = 'INSERT' THEN
                SELECT id, report_code, version, status
                  INTO original_report
                  FROM laboratory_reliability_reports
                 WHERE id = NEW.original_report_id
                 FOR UPDATE;

                SELECT id, report_code, version, status, supersedes_report_id
                  INTO replacement_report
                  FROM laboratory_reliability_reports
                 WHERE id = NEW.replacement_report_id
                 FOR UPDATE;

                SELECT id, report_id, channel, recipient_name, recipient_email
                  INTO original_delivery
                  FROM laboratory_reliability_report_deliveries
                 WHERE id = NEW.original_delivery_id
                 FOR UPDATE;

                IF NOT FOUND
                   OR original_report.status <> 'superseded'
                   OR replacement_report.status <> 'approved'
                   OR replacement_report.supersedes_report_id <> original_report.id
                   OR replacement_report.report_code <> original_report.report_code
                   OR replacement_report.version <> original_report.version + 1
                   OR original_delivery.report_id <> original_report.id
                   OR NEW.recipient_name IS DISTINCT FROM original_delivery.recipient_name
                   OR NEW.recipient_email IS DISTINCT FROM original_delivery.recipient_email
                   OR NEW.channel IS DISTINCT FROM original_delivery.channel
                   OR NEW.status <> 'pending_notification'
                   OR NEW.notified_at IS NOT NULL
                   OR NEW.notification_evidence_reference IS NOT NULL
                   OR NEW.notified_by IS NOT NULL
                   OR NEW.acknowledged_at IS NOT NULL
                   OR NEW.acknowledgement_reference IS NOT NULL
                   OR NEW.acknowledged_by IS NOT NULL
                   OR NEW.replacement_delivery_id IS NOT NULL THEN
                    RAISE EXCEPTION 'Reliability report notice must link the exact superseded delivery and its approved direct replacement';
                END IF;
                RETURN NEW;
            END IF;

            IF OLD.replacement_delivery_id IS NULL
               AND NEW.replacement_delivery_id IS NOT NULL THEN
                SELECT id, report_id, channel, recipient_name, recipient_email
                  INTO replacement_delivery
                  FROM laboratory_reliability_report_deliveries
                 WHERE id = NEW.replacement_delivery_id
                 FOR UPDATE;

                IF NOT FOUND
                   OR replacement_delivery.report_id <> NEW.replacement_report_id
                   OR replacement_delivery.channel IS DISTINCT FROM NEW.channel
                   OR replacement_delivery.recipient_name IS DISTINCT FROM NEW.recipient_name
                   OR replacement_delivery.recipient_email IS DISTINCT FROM NEW.recipient_email THEN
                    RAISE EXCEPTION 'Replacement delivery must match the approved replacement report and exact notified customer';
                END IF;
            END IF;

            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_lab_reliability_notice_linkage_guard
        BEFORE INSERT OR UPDATE ON laboratory_reliability_report_notices
        FOR EACH ROW
        EXECUTE FUNCTION guard_lab_reliability_report_notice_linkage()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_lab_reliability_notice_linkage_guard ON laboratory_reliability_report_notices")
    op.execute("DROP FUNCTION IF EXISTS guard_lab_reliability_report_notice_linkage()")
