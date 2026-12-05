"""Enforce one-way customer notice lifecycle at database level."""
from alembic import op

revision = "0147_reliability_notice_database_guard"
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

            IF OLD.status = 'pending_notification' AND NEW.status = 'notified' THEN
                IF (to_jsonb(OLD) - ARRAY[
                    'status', 'notified_at', 'notification_evidence_reference',
                    'notification_notes', 'notified_by'
                ]) IS DISTINCT FROM (to_jsonb(NEW) - ARRAY[
                    'status', 'notified_at', 'notification_evidence_reference',
                    'notification_notes', 'notified_by'
                ]) THEN
                    RAISE EXCEPTION 'Reliability report notice identity cannot be changed';
                END IF;
                IF NEW.notified_at IS NULL
                    OR NULLIF(BTRIM(NEW.notification_evidence_reference), '') IS NULL
                    OR NEW.notified_by IS NULL
                THEN
                    RAISE EXCEPTION 'Notification transition requires timestamp, evidence, and actor';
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
                ]) THEN
                    RAISE EXCEPTION 'Previously recorded notification evidence cannot be changed';
                END IF;
                IF NEW.acknowledged_at IS NULL
                    OR NULLIF(BTRIM(NEW.acknowledgement_reference), '') IS NULL
                    OR NEW.acknowledged_by IS NULL
                THEN
                    RAISE EXCEPTION 'Acknowledgement transition requires timestamp, evidence, and actor';
                END IF;
                RETURN NEW;
            END IF;

            IF OLD.status = NEW.status THEN
                IF (to_jsonb(OLD) - 'replacement_delivery_id')
                    IS DISTINCT FROM (to_jsonb(NEW) - 'replacement_delivery_id') THEN
                    RAISE EXCEPTION 'Notice evidence can only change during its lifecycle transition';
                END IF;
                IF OLD.status NOT IN ('notified', 'acknowledged')
                    OR OLD.replacement_delivery_id IS NOT NULL
                    OR NEW.replacement_delivery_id IS NULL
                THEN
                    RAISE EXCEPTION 'Replacement delivery can only be linked once';
                END IF;
                RETURN NEW;
            END IF;

            RAISE EXCEPTION 'Invalid reliability report notice lifecycle transition';
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER trg_lab_reliability_notice_guard
        BEFORE UPDATE OR DELETE ON laboratory_reliability_report_notices
        FOR EACH ROW
        EXECUTE FUNCTION guard_laboratory_reliability_report_notice()
    """)


def downgrade() -> None:
    op.execute(
        "DROP TRIGGER IF EXISTS trg_lab_reliability_notice_guard "
        "ON laboratory_reliability_report_notices"
    )
    op.execute("DROP FUNCTION IF EXISTS guard_laboratory_reliability_report_notice()")
