"""Mirror reliability supersession-notice immutability and one-way lifecycle in PostgreSQL."""

from alembic import op

revision = "0229_lab_reliability_notice_lifecycle_guard"
down_revision = "0228_ic_failure_analysis_evidence_unique_sources"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_lab_reliability_report_notice_lifecycle()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            replacement_delivery RECORD;
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Reliability report notice history cannot be deleted';
            END IF;

            IF (to_jsonb(OLD) - ARRAY[
                'status', 'notified_at', 'notification_evidence_reference',
                'notification_notes', 'notified_by', 'acknowledged_at',
                'acknowledgement_reference', 'acknowledgement_notes',
                'acknowledged_by', 'replacement_delivery_id'
            ]) IS DISTINCT FROM (to_jsonb(NEW) - ARRAY[
                'status', 'notified_at', 'notification_evidence_reference',
                'notification_notes', 'notified_by', 'acknowledged_at',
                'acknowledgement_reference', 'acknowledgement_notes',
                'acknowledged_by', 'replacement_delivery_id'
            ]) THEN
                RAISE EXCEPTION 'Reliability report notice identity and linkage are immutable';
            END IF;

            IF OLD.status = NEW.status THEN
                IF OLD.replacement_delivery_id IS NOT NULL
                   OR NEW.replacement_delivery_id IS NULL
                   OR (to_jsonb(OLD) - ARRAY['replacement_delivery_id'])
                      IS DISTINCT FROM (to_jsonb(NEW) - ARRAY['replacement_delivery_id'])
                   OR OLD.status NOT IN ('notified', 'acknowledged') THEN
                    RAISE EXCEPTION 'Notice evidence can only be recorded during its one-way lifecycle transition; replacement delivery can only be linked once after notification';
                END IF;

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
                RETURN NEW;
            END IF;

            IF OLD.status = 'pending_notification' AND NEW.status = 'notified' THEN
                IF (to_jsonb(OLD) - ARRAY[
                    'status', 'notified_at', 'notification_evidence_reference',
                    'notification_notes', 'notified_by'
                ]) IS DISTINCT FROM (to_jsonb(NEW) - ARRAY[
                    'status', 'notified_at', 'notification_evidence_reference',
                    'notification_notes', 'notified_by'
                ])
                   OR OLD.notified_at IS NOT NULL
                   OR OLD.notification_evidence_reference IS NOT NULL
                   OR OLD.notified_by IS NOT NULL
                   OR NEW.notified_at IS NULL
                   OR NULLIF(BTRIM(NEW.notification_evidence_reference), '') IS NULL
                   OR NEW.notified_by IS NULL
                   OR NEW.acknowledged_at IS NOT NULL
                   OR NEW.acknowledgement_reference IS NOT NULL
                   OR NEW.acknowledgement_notes IS NOT NULL
                   OR NEW.acknowledged_by IS NOT NULL THEN
                    RAISE EXCEPTION 'Reliability notice notification requires a single complete, immutable notification transition';
                END IF;
                RETURN NEW;
            END IF;

            IF OLD.status = 'notified' AND NEW.status = 'acknowledged' THEN
                IF (to_jsonb(OLD) - ARRAY[
                    'status', 'acknowledged_at', 'acknowledgement_reference',
                    'acknowledgement_notes', 'acknowledged_by'
                ]) IS DISTINCT FROM (to_jsonb(NEW) - ARRAY[
                    'status', 'acknowledged_at', 'acknowledgement_reference',
                    'acknowledgement_notes', 'acknowledged_by'
                ])
                   OR OLD.acknowledged_at IS NOT NULL
                   OR OLD.acknowledgement_reference IS NOT NULL
                   OR OLD.acknowledgement_notes IS NOT NULL
                   OR OLD.acknowledged_by IS NOT NULL
                   OR NEW.acknowledged_at IS NULL
                   OR NULLIF(BTRIM(NEW.acknowledgement_reference), '') IS NULL
                   OR NEW.acknowledged_by IS NULL THEN
                    RAISE EXCEPTION 'Reliability notice acknowledgement requires a single complete transition without rewriting notification evidence';
                END IF;
                RETURN NEW;
            END IF;

            RAISE EXCEPTION 'Reliability report notice permits only pending_notification -> notified -> acknowledged';
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_lab_reliability_notice_lifecycle_guard
        BEFORE UPDATE OR DELETE ON laboratory_reliability_report_notices
        FOR EACH ROW
        EXECUTE FUNCTION guard_lab_reliability_report_notice_lifecycle()
    """)


def downgrade() -> None:
    # Drop both the canonical trigger name and the earlier descriptive name
    # used by the first migration draft. The function cannot be removed while
    # any trigger still references it.
    op.execute("DROP TRIGGER IF EXISTS trg_lab_reliability_notice_lifecycle_guard ON laboratory_reliability_report_notices")
    op.execute("DROP TRIGGER IF EXISTS trg_lab_reliability_report_notice_lifecycle_guard ON laboratory_reliability_report_notices")
    op.execute("DROP FUNCTION IF EXISTS guard_lab_reliability_report_notice_lifecycle()")
