"""Enforce one-way customer report-notice lifecycle at database level."""
from alembic import op

revision = "0147_reliability_notice_database_state_guard"
down_revision = "0146_reliability_database_immutability"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE FUNCTION guard_laboratory_reliability_report_notice()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Reliability report notice history cannot be deleted';
            END IF;

            IF (OLD.original_report_id, OLD.replacement_report_id,
                OLD.original_delivery_id, OLD.recipient_name, OLD.recipient_email,
                OLD.channel, OLD.created_at)
               IS DISTINCT FROM
               (NEW.original_report_id, NEW.replacement_report_id,
                NEW.original_delivery_id, NEW.recipient_name, NEW.recipient_email,
                NEW.channel, NEW.created_at)
            THEN
                RAISE EXCEPTION 'Reliability report notice identity is immutable';
            END IF;

            IF OLD.status = 'pending_notification' AND NEW.status = 'notified' THEN
                IF OLD.notified_at IS NOT NULL
                    OR OLD.notification_evidence_reference IS NOT NULL
                    OR OLD.notification_notes IS NOT NULL
                    OR OLD.notified_by IS NOT NULL
                    OR NEW.notified_at IS NULL
                    OR NEW.notification_evidence_reference IS NULL
                    OR NEW.notified_by IS NULL
                    OR NEW.acknowledged_at IS NOT NULL
                    OR NEW.acknowledgement_reference IS NOT NULL
                    OR NEW.acknowledgement_notes IS NOT NULL
                    OR NEW.acknowledged_by IS NOT NULL
                    OR OLD.replacement_delivery_id IS DISTINCT FROM NEW.replacement_delivery_id
                THEN
                    RAISE EXCEPTION 'Reliability report notification evidence is incomplete or rewritten';
                END IF;
                RETURN NEW;
            ELSIF OLD.status = 'notified' AND NEW.status = 'acknowledged' THEN
                IF (OLD.notified_at, OLD.notification_evidence_reference,
                    OLD.notification_notes, OLD.notified_by)
                   IS DISTINCT FROM
                   (NEW.notified_at, NEW.notification_evidence_reference,
                    NEW.notification_notes, NEW.notified_by)
                    OR OLD.acknowledged_at IS NOT NULL
                    OR OLD.acknowledgement_reference IS NOT NULL
                    OR OLD.acknowledgement_notes IS NOT NULL
                    OR OLD.acknowledged_by IS NOT NULL
                    OR NEW.acknowledged_at IS NULL
                    OR NEW.acknowledgement_reference IS NULL
                    OR NEW.acknowledged_by IS NULL
                    OR OLD.replacement_delivery_id IS DISTINCT FROM NEW.replacement_delivery_id
                THEN
                    RAISE EXCEPTION 'Reliability report acknowledgement evidence is incomplete or rewritten';
                END IF;
                RETURN NEW;
            ELSIF OLD.status = NEW.status THEN
                IF OLD.status IN ('notified', 'acknowledged')
                    AND OLD.replacement_delivery_id IS NULL
                    AND NEW.replacement_delivery_id IS NOT NULL
                    AND (OLD.notified_at, OLD.notification_evidence_reference,
                         OLD.notification_notes, OLD.notified_by,
                         OLD.acknowledged_at, OLD.acknowledgement_reference,
                         OLD.acknowledgement_notes, OLD.acknowledged_by)
                        IS NOT DISTINCT FROM
                        (NEW.notified_at, NEW.notification_evidence_reference,
                         NEW.notification_notes, NEW.notified_by,
                         NEW.acknowledged_at, NEW.acknowledgement_reference,
                         NEW.acknowledgement_notes, NEW.acknowledged_by)
                THEN
                    RETURN NEW;
                END IF;
            END IF;

            RAISE EXCEPTION 'Invalid reliability report notice lifecycle update';
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_lab_reliability_notice_state_guard
        BEFORE UPDATE OR DELETE ON laboratory_reliability_report_notices
        FOR EACH ROW
        EXECUTE FUNCTION guard_laboratory_reliability_report_notice()
    """)


def downgrade() -> None:
    op.execute(
        "DROP TRIGGER IF EXISTS trg_lab_reliability_notice_state_guard "
        "ON laboratory_reliability_report_notices"
    )
    op.execute("DROP FUNCTION IF EXISTS guard_laboratory_reliability_report_notice()")
