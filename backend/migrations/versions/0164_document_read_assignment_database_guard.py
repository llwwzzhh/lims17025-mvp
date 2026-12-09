"""Enforce immutable controlled-document reading history in PostgreSQL."""

from alembic import op

revision = "0164_document_read_assignment_database_guard"
down_revision = "0163_environmental_reading_database_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE FUNCTION guard_document_read_assignment_mutation()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Document reading assignments cannot be deleted';
            END IF;
            IF (to_jsonb(NEW) - ARRAY['status', 'acknowledged_at', 'acknowledgement_text'])
               IS DISTINCT FROM
               (to_jsonb(OLD) - ARRAY['status', 'acknowledged_at', 'acknowledgement_text']) THEN
                RAISE EXCEPTION 'Document reading assignment identity and due date are immutable';
            END IF;
            IF OLD.status <> 'assigned'
               OR NEW.status <> 'acknowledged'
               OR NEW.acknowledged_at IS NULL
               OR NEW.acknowledgement_text IS NULL
               OR length(trim(NEW.acknowledgement_text)) = 0 THEN
                RAISE EXCEPTION 'Only one complete assigned-to-acknowledged transition is permitted';
            END IF;
            RETURN NEW;
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER trg_document_read_assignments_immutable
        BEFORE UPDATE OR DELETE ON document_read_assignments
        FOR EACH ROW
        EXECUTE FUNCTION guard_document_read_assignment_mutation()
    """)
    op.execute("""
        CREATE FUNCTION reject_document_read_event_mutation()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION 'Document reading assignment events are append-only';
            RETURN NULL;
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER trg_document_read_assignment_events_immutable
        BEFORE UPDATE OR DELETE ON document_read_assignment_events
        FOR EACH ROW
        EXECUTE FUNCTION reject_document_read_event_mutation()
    """)


def downgrade() -> None:
    op.execute(
        "DROP TRIGGER IF EXISTS trg_document_read_assignment_events_immutable "
        "ON document_read_assignment_events"
    )
    op.execute("DROP FUNCTION IF EXISTS reject_document_read_event_mutation()")
    op.execute(
        "DROP TRIGGER IF EXISTS trg_document_read_assignments_immutable "
        "ON document_read_assignments"
    )
    op.execute("DROP FUNCTION IF EXISTS guard_document_read_assignment_mutation()")
