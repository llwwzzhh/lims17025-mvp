"""Enforce required-reading assignment and acknowledgement provenance in PostgreSQL."""

from alembic import op

revision = "0213_document_read_acknowledgement_provenance"
down_revision = "0212_controlled_document_archive_approval_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE FUNCTION validate_document_read_assignment_insert()
        RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE eligible boolean;
        BEGIN
            IF NEW.status <> 'assigned'
               OR NEW.acknowledged_at IS NOT NULL
               OR NEW.acknowledgement_text IS NOT NULL THEN
                RAISE EXCEPTION 'A required-reading assignment must start unacknowledged';
            END IF;
            IF NEW.due_at IS NOT NULL AND NEW.due_at <= now() THEN
                RAISE EXCEPTION 'Required-reading due date must be in the future';
            END IF;
            SELECT (
                dv.status = 'approved'
                AND cd.status = 'active'
                AND cd.current_version = dv.version
                AND u.is_active = true
            ) INTO eligible
            FROM document_versions dv
            JOIN controlled_documents cd ON cd.id = dv.document_id
            JOIN users u ON u.id = NEW.user_id
            WHERE dv.id = NEW.document_version_id;
            IF COALESCE(eligible, false) = false THEN
                RAISE EXCEPTION 'Required reading must target an active user and current approved active document version';
            END IF;
            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_document_read_assignment_insert_guard
        BEFORE INSERT ON document_read_assignments
        FOR EACH ROW EXECUTE FUNCTION validate_document_read_assignment_insert();
    """)
    op.execute("""
        CREATE FUNCTION validate_document_read_acknowledgement()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF NEW.status = 'acknowledged' AND (
                NEW.acknowledged_at IS NULL
                OR NEW.acknowledged_at < OLD.created_at
                OR NEW.acknowledged_at > now()
                OR NEW.acknowledgement_text IS NULL
                OR length(trim(NEW.acknowledgement_text)) < 15
            ) THEN
                RAISE EXCEPTION 'Acknowledgement requires a substantive statement and valid non-future timestamp';
            END IF;
            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_document_read_acknowledgement_provenance
        BEFORE UPDATE ON document_read_assignments
        FOR EACH ROW EXECUTE FUNCTION validate_document_read_acknowledgement();
    """)
    op.execute("""
        CREATE FUNCTION validate_document_read_assignment_event_insert()
        RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE parent record;
        BEGIN
            SELECT user_id, assigned_by, status, acknowledgement_text,
                   dv.version, cd.document_code
            INTO parent
            FROM document_read_assignments a
            JOIN document_versions dv ON dv.id = a.document_version_id
            JOIN controlled_documents cd ON cd.id = dv.document_id
            WHERE a.id = NEW.assignment_id;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'Reading event must reference an existing assignment';
            END IF;
            IF NEW.event_type = 'assigned' THEN
                IF NEW.actor_id <> parent.assigned_by
                   OR parent.status <> 'assigned'
                   OR NEW.details->>'document_code' IS DISTINCT FROM parent.document_code
                   OR NEW.details->>'version' IS DISTINCT FROM parent.version THEN
                    RAISE EXCEPTION 'Assignment event must preserve its actor and exact document version';
                END IF;
            ELSIF NEW.event_type = 'acknowledged' THEN
                IF NEW.actor_id <> parent.user_id
                   OR parent.status <> 'acknowledged'
                   OR NEW.details->>'acknowledgement_text' IS DISTINCT FROM parent.acknowledgement_text THEN
                    RAISE EXCEPTION 'Acknowledgement event must preserve the assignee and exact acknowledgement';
                END IF;
            ELSE
                RAISE EXCEPTION 'Unsupported required-reading event type';
            END IF;
            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_document_read_assignment_event_insert_guard
        BEFORE INSERT ON document_read_assignment_events
        FOR EACH ROW EXECUTE FUNCTION validate_document_read_assignment_event_insert();
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_document_read_assignment_event_insert_guard ON document_read_assignment_events")
    op.execute("DROP FUNCTION IF EXISTS validate_document_read_assignment_event_insert()")
    op.execute("DROP TRIGGER IF EXISTS trg_document_read_acknowledgement_provenance ON document_read_assignments")
    op.execute("DROP FUNCTION IF EXISTS validate_document_read_acknowledgement()")
    op.execute("DROP TRIGGER IF EXISTS trg_document_read_assignment_insert_guard ON document_read_assignments")
    op.execute("DROP FUNCTION IF EXISTS validate_document_read_assignment_insert()")
