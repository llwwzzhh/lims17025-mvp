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
            linkage RECORD;
            replacement_delivery RECORD;
        BEGIN
            IF TG_OP = 'INSERT' THEN
                SELECT
                    o.id AS original_id, o.report_code AS original_code,
                    o.version AS original_version, o.status AS original_status,
                    r.id AS replacement_id, r.report_code AS replacement_code,
                    r.version AS replacement_version, r.status AS replacement_status,
                    r.supersedes_report_id,
                    d.report_id AS delivery_report_id, d.channel AS delivery_channel,
                    d.recipient_name AS delivery_recipient_name,
                    d.recipient_email AS delivery_recipient_email
                  INTO linkage
                  FROM laboratory_reliability_reports o
                  JOIN laboratory_reliability_reports r ON r.id = NEW.replacement_report_id
                  JOIN laboratory_reliability_report_deliveries d ON d.id = NEW.original_delivery_id
                 WHERE o.id = NEW.original_report_id
                 FOR UPDATE OF o, r, d;

                IF NOT FOUND THEN
                    RAISE EXCEPTION 'Reliability report notice references missing report or delivery records';
                END IF;

                IF linkage.original_status <> 'superseded'
                   OR linkage.replacement_status <> 'approved'
                   OR linkage.supersedes_report_id <> linkage.original_id
                   OR linkage.replacement_code <> linkage.original_code
                   OR linkage.replacement_version <> linkage.original_version + 1
                   OR linkage.delivery_report_id <> linkage.original_id
                   OR NEW.recipient_name IS DISTINCT FROM linkage.delivery_recipient_name
                   OR NEW.recipient_email IS DISTINCT FROM linkage.delivery_recipient_email
                   OR NEW.channel IS DISTINCT FROM linkage.delivery_channel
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

                IF NOT FOUND THEN
                    RAISE EXCEPTION 'Replacement delivery record does not exist';
                END IF;

                IF replacement_delivery.report_id <> NEW.replacement_report_id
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
        CREATE CONSTRAINT TRIGGER trg_lab_reliability_notice_linkage_guard
        AFTER INSERT OR UPDATE ON laboratory_reliability_report_notices
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW
        EXECUTE FUNCTION guard_lab_reliability_report_notice_linkage()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_lab_reliability_notice_linkage_guard ON laboratory_reliability_report_notices")
    op.execute("DROP FUNCTION IF EXISTS guard_lab_reliability_report_notice_linkage()")
