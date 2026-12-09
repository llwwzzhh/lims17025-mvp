"""Enforce append-only reliability history and customer notice/import lifecycles in PostgreSQL."""

from alembic import op

revision = "0186_lab_reliability_evidence_database_guards"
down_revision = "0185_lab_reliability_observation_database_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION reject_lab_reliability_evidence_mutation()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION 'Laboratory reliability lifecycle and delivery evidence is append-only';
        END;
        $$;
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
            EXECUTE FUNCTION reject_lab_reliability_evidence_mutation()
        """)

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_lab_reliability_import_batch_lifecycle()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Reliability import source evidence cannot be deleted';
            END IF;

            IF (to_jsonb(OLD) - ARRAY['status', 'committed_by', 'committed_at'])
               IS DISTINCT FROM
               (to_jsonb(NEW) - ARRAY['status', 'committed_by', 'committed_at']) THEN
                RAISE EXCEPTION 'Reliability import source and parsed preview are immutable';
            END IF;

            IF OLD.status <> 'previewed' OR NEW.status <> 'committed'
               OR OLD.committed_by IS NOT NULL OR OLD.committed_at IS NOT NULL
               OR NEW.committed_by IS NULL OR NEW.committed_at IS NULL THEN
                RAISE EXCEPTION 'Reliability import batch only permits previewed -> committed with actor and timestamp';
            END IF;
            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_lab_reliability_import_batch_lifecycle_guard
        BEFORE UPDATE OR DELETE ON laboratory_reliability_import_batches
        FOR EACH ROW
        EXECUTE FUNCTION guard_lab_reliability_import_batch_lifecycle()
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_lab_reliability_report_notice_lifecycle()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Reliability report customer notice evidence cannot be deleted';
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
                RAISE EXCEPTION 'Reliability report notice identity is immutable';
            END IF;

            IF OLD.status = 'pending_notification' AND NEW.status = 'notified' THEN
                IF OLD.notified_at IS NOT NULL OR OLD.notification_evidence_reference IS NOT NULL
                   OR OLD.notified_by IS NOT NULL
                   OR NEW.notified_at IS NULL
                   OR NULLIF(BTRIM(NEW.notification_evidence_reference), '') IS NULL
                   OR NEW.notified_by IS NULL
                   OR NEW.acknowledged_at IS DISTINCT FROM OLD.acknowledged_at
                   OR NEW.acknowledgement_reference IS DISTINCT FROM OLD.acknowledgement_reference
                   OR NEW.acknowledgement_notes IS DISTINCT FROM OLD.acknowledgement_notes
                   OR NEW.acknowledged_by IS DISTINCT FROM OLD.acknowledged_by
                   OR (OLD.replacement_delivery_id IS NOT NULL
                       AND NEW.replacement_delivery_id IS DISTINCT FROM OLD.replacement_delivery_id) THEN
                    RAISE EXCEPTION 'Reliability report notification requires evidence, actor and timestamp';
                END IF;
                RETURN NEW;
            END IF;

            IF OLD.status = 'notified' AND NEW.status = 'acknowledged' THEN
                IF NEW.notified_at IS DISTINCT FROM OLD.notified_at
                   OR NEW.notification_evidence_reference IS DISTINCT FROM OLD.notification_evidence_reference
                   OR NEW.notification_notes IS DISTINCT FROM OLD.notification_notes
                   OR NEW.notified_by IS DISTINCT FROM OLD.notified_by
                   OR OLD.acknowledged_at IS NOT NULL
                   OR OLD.acknowledgement_reference IS NOT NULL
                   OR OLD.acknowledged_by IS NOT NULL
                   OR NEW.acknowledged_at IS NULL
                   OR NULLIF(BTRIM(NEW.acknowledgement_reference), '') IS NULL
                   OR NEW.acknowledged_by IS NULL
                   OR (OLD.replacement_delivery_id IS NOT NULL
                       AND NEW.replacement_delivery_id IS DISTINCT FROM OLD.replacement_delivery_id) THEN
                    RAISE EXCEPTION 'Reliability report acknowledgement requires evidence, actor and timestamp';
                END IF;
                RETURN NEW;
            END IF;

            IF OLD.status = NEW.status
               AND OLD.replacement_delivery_id IS NULL
               AND NEW.replacement_delivery_id IS NOT NULL
               AND NEW.status IN ('notified', 'acknowledged')
               AND (to_jsonb(OLD) - 'replacement_delivery_id')
                   IS NOT DISTINCT FROM (to_jsonb(NEW) - 'replacement_delivery_id') THEN
                RETURN NEW;
            END IF;

            RAISE EXCEPTION 'Reliability report notice lifecycle transition is not permitted';
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_lab_reliability_report_notice_lifecycle_guard
        BEFORE UPDATE OR DELETE ON laboratory_reliability_report_notices
        FOR EACH ROW
        EXECUTE FUNCTION guard_lab_reliability_report_notice_lifecycle()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_lab_reliability_report_notice_lifecycle_guard ON laboratory_reliability_report_notices")
    op.execute("DROP FUNCTION IF EXISTS guard_lab_reliability_report_notice_lifecycle()")
    op.execute("DROP TRIGGER IF EXISTS trg_lab_reliability_import_batch_lifecycle_guard ON laboratory_reliability_import_batches")
    op.execute("DROP FUNCTION IF EXISTS guard_lab_reliability_import_batch_lifecycle()")
    for table, trigger in (
        ("laboratory_reliability_events", "trg_lab_reliability_events_immutable"),
        ("laboratory_reliability_report_deliveries", "trg_lab_reliability_deliveries_immutable"),
        ("laboratory_reliability_report_artifacts", "trg_lab_reliability_artifacts_immutable"),
    ):
        op.execute(f"DROP TRIGGER IF EXISTS {trigger} ON {table}")
    op.execute("DROP FUNCTION IF EXISTS reject_lab_reliability_evidence_mutation()")
