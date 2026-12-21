"""Add independently approved controlled-document retirement lifecycle."""

from alembic import op

revision = "0236_controlled_document_retirement_lifecycle"
down_revision = "0235_quality_objective_active_user_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS document_retirement_requests (
            id SERIAL PRIMARY KEY,
            document_id INTEGER NOT NULL REFERENCES controlled_documents(id) ON DELETE RESTRICT,
            reason TEXT NOT NULL,
            replacement_document_id INTEGER NULL REFERENCES controlled_documents(id) ON DELETE RESTRICT,
            requested_by INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            requested_at TIMESTAMPTZ NOT NULL,
            status VARCHAR(20) NOT NULL DEFAULT 'pending',
            decided_by INTEGER NULL REFERENCES users(id) ON DELETE RESTRICT,
            decided_at TIMESTAMPTZ NULL,
            decision_notes TEXT NULL,
            CONSTRAINT ck_document_retirement_request_status
                CHECK (status IN ('pending', 'approved', 'rejected')),
            CONSTRAINT ck_document_retirement_request_reason
                CHECK (length(btrim(reason)) >= 10),
            CONSTRAINT ck_document_retirement_not_self_replacement
                CHECK (replacement_document_id IS NULL OR replacement_document_id <> document_id),
            CONSTRAINT ck_document_retirement_decision_pair
                CHECK (
                    (status = 'pending' AND decided_by IS NULL AND decided_at IS NULL)
                    OR
                    (status IN ('approved', 'rejected') AND decided_by IS NOT NULL AND decided_at IS NOT NULL)
                )
        )
    """)
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_document_retirement_requests_document
        ON document_retirement_requests(document_id, requested_at DESC)
    """)
    op.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS uq_document_retirement_one_pending
        ON document_retirement_requests(document_id)
        WHERE status = 'pending'
    """)
    op.execute("""
        DO $constraints$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint
                WHERE conname = 'ck_document_retirement_request_status'
                  AND conrelid = 'document_retirement_requests'::regclass
            ) THEN
                ALTER TABLE document_retirement_requests
                ADD CONSTRAINT ck_document_retirement_request_status
                CHECK (status IN ('pending', 'approved', 'rejected'));
            END IF;
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint
                WHERE conname = 'ck_document_retirement_request_reason'
                  AND conrelid = 'document_retirement_requests'::regclass
            ) THEN
                ALTER TABLE document_retirement_requests
                ADD CONSTRAINT ck_document_retirement_request_reason
                CHECK (length(btrim(reason)) >= 10);
            END IF;
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint
                WHERE conname = 'ck_document_retirement_not_self_replacement'
                  AND conrelid = 'document_retirement_requests'::regclass
            ) THEN
                ALTER TABLE document_retirement_requests
                ADD CONSTRAINT ck_document_retirement_not_self_replacement
                CHECK (replacement_document_id IS NULL OR replacement_document_id <> document_id);
            END IF;
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint
                WHERE conname = 'ck_document_retirement_decision_pair'
                  AND conrelid = 'document_retirement_requests'::regclass
            ) THEN
                ALTER TABLE document_retirement_requests
                ADD CONSTRAINT ck_document_retirement_decision_pair
                CHECK (
                    (status = 'pending' AND decided_by IS NULL AND decided_at IS NULL)
                    OR
                    (status IN ('approved', 'rejected') AND decided_by IS NOT NULL AND decided_at IS NOT NULL)
                );
            END IF;
        END;
        $constraints$
    """)
    op.execute("""
        CREATE FUNCTION guard_document_retirement_request()
        RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE
            doc_status TEXT;
            replacement_status TEXT;
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Document retirement requests are immutable and cannot be deleted';
            END IF;
            IF TG_OP = 'INSERT' THEN
                IF NEW.status <> 'pending' OR NEW.decided_by IS NOT NULL
                   OR NEW.decided_at IS NOT NULL OR NEW.decision_notes IS NOT NULL THEN
                    RAISE EXCEPTION 'New document retirement requests must start pending without decision provenance';
                END IF;
                IF NEW.requested_at > CURRENT_TIMESTAMP OR length(btrim(NEW.reason)) < 10 THEN
                    RAISE EXCEPTION 'Document retirement request requires a valid reason and non-future timestamp';
                END IF;
                IF NOT EXISTS (SELECT 1 FROM users WHERE id = NEW.requested_by AND is_active = TRUE) THEN
                    RAISE EXCEPTION 'Document retirement requester must be an active user';
                END IF;
                SELECT status INTO doc_status FROM controlled_documents WHERE id = NEW.document_id FOR UPDATE;
                IF doc_status IS DISTINCT FROM 'active' THEN
                    RAISE EXCEPTION 'Only active controlled documents can be submitted for retirement';
                END IF;
                IF NEW.replacement_document_id IS NOT NULL THEN
                    SELECT status INTO replacement_status FROM controlled_documents
                    WHERE id = NEW.replacement_document_id FOR UPDATE;
                    IF replacement_status IS DISTINCT FROM 'active' THEN
                        RAISE EXCEPTION 'Replacement controlled document must be active';
                    END IF;
                END IF;
                RETURN NEW;
            END IF;
            IF (to_jsonb(NEW) - ARRAY['status', 'decided_by', 'decided_at', 'decision_notes'])
               IS DISTINCT FROM
               (to_jsonb(OLD) - ARRAY['status', 'decided_by', 'decided_at', 'decision_notes']) THEN
                RAISE EXCEPTION 'Document retirement request identity and rationale are immutable';
            END IF;
            IF OLD.status <> 'pending' OR NEW.status NOT IN ('approved', 'rejected')
               OR NEW.decided_by IS NULL OR NEW.decided_by = OLD.requested_by
               OR NEW.decided_at IS NULL OR NEW.decided_at < OLD.requested_at
               OR NEW.decided_at > CURRENT_TIMESTAMP
               OR length(btrim(COALESCE(NEW.decision_notes, ''))) < 10 THEN
                RAISE EXCEPTION 'Retirement decision requires a distinct approver, valid timestamp and substantive notes';
            END IF;
            IF NOT EXISTS (SELECT 1 FROM users WHERE id = NEW.decided_by AND is_active = TRUE) THEN
                RAISE EXCEPTION 'Document retirement approver must be an active user';
            END IF;
            IF NEW.status = 'approved' THEN
                IF NEW.replacement_document_id IS NOT NULL THEN
                    SELECT status INTO replacement_status FROM controlled_documents
                    WHERE id = NEW.replacement_document_id;
                    IF replacement_status IS DISTINCT FROM 'active' THEN
                        RAISE EXCEPTION 'Replacement controlled document must remain active at retirement approval';
                    END IF;
                END IF;
            END IF;
            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_document_retirement_request_guard
        BEFORE INSERT OR UPDATE OR DELETE ON document_retirement_requests
        FOR EACH ROW EXECUTE FUNCTION guard_document_retirement_request()
    """)
    op.execute("""
        CREATE FUNCTION guard_new_test_task_active_method()
        RETURNS trigger LANGUAGE plpgsql AS $retirement$
        DECLARE
            template_method_document_id INTEGER;
            template_method_version TEXT;
            template_is_active BOOLEAN;
            method_status TEXT;
            method_current_version TEXT;
            method_version_status TEXT;
        BEGIN
            SELECT method_document_id, method_version, is_active
            INTO template_method_document_id, template_method_version, template_is_active
            FROM test_templates
            WHERE id = NEW.template_id
            FOR UPDATE;
            IF NOT FOUND OR template_is_active IS DISTINCT FROM TRUE
               OR template_method_document_id IS NULL THEN
                RAISE EXCEPTION 'New test tasks require an active template linked to a controlled method';
            END IF;
            SELECT status, current_version
            INTO method_status, method_current_version
            FROM controlled_documents
            WHERE id = template_method_document_id
            FOR UPDATE;
            SELECT status INTO method_version_status
            FROM document_versions
            WHERE document_id = template_method_document_id
              AND version = template_method_version
            FOR UPDATE;
            IF NEW.status <> 'planned'
               OR method_status IS DISTINCT FROM 'active'
               OR template_method_version IS NULL
               OR template_method_version IS DISTINCT FROM method_current_version
               OR method_version_status IS DISTINCT FROM 'approved'
               OR (NEW.method_version IS NOT NULL AND NEW.method_version IS DISTINCT FROM template_method_version) THEN
                RAISE EXCEPTION 'New test tasks must pin the current approved revision of an active controlled method';
            END IF;
            NEW.method_version := template_method_version;
            RETURN NEW;
        END;
        $retirement$;
    """)
    op.execute("""
        CREATE TRIGGER trg_test_task_active_controlled_method
        BEFORE INSERT ON test_tasks
        FOR EACH ROW EXECUTE FUNCTION guard_new_test_task_active_method()
    """)
    op.execute("""
        CREATE FUNCTION apply_document_retirement_approval()
        RETURNS trigger LANGUAGE plpgsql AS $retirement$
        DECLARE
            open_task_id INTEGER;
        BEGIN
            IF NEW.status = 'approved' THEN
                PERFORM 1 FROM controlled_documents
                WHERE id = NEW.document_id AND status = 'active'
                FOR UPDATE;
                IF NOT FOUND THEN
                    RAISE EXCEPTION 'Only an active controlled document can be retired';
                END IF;
                SELECT task.id INTO open_task_id
                FROM test_tasks AS task
                JOIN test_templates AS template ON template.id = task.template_id
                WHERE template.method_document_id = NEW.document_id
                  AND task.status IN ('planned', 'in_progress')
                LIMIT 1;
                IF open_task_id IS NOT NULL THEN
                    RAISE EXCEPTION 'Cannot retire a controlled method while planned or in-progress tasks still reference it';
                END IF;
                UPDATE controlled_documents
                SET status = 'obsolete'
                WHERE id = NEW.document_id AND status = 'active';
                IF NOT FOUND THEN
                    RAISE EXCEPTION 'Only an active controlled document can be retired';
                END IF;
            END IF;
            RETURN NEW;
        END;
        $retirement$;
    """)
    op.execute("""
        CREATE TRIGGER trg_apply_document_retirement_approval
        AFTER UPDATE OF status ON document_retirement_requests
        FOR EACH ROW EXECUTE FUNCTION apply_document_retirement_approval()
    """)
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_controlled_document_update()
        RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE version_changed boolean;
        BEGIN
            IF (to_jsonb(NEW) - ARRAY['status', 'current_version'])
               IS DISTINCT FROM
               (to_jsonb(OLD) - ARRAY['status', 'current_version']) THEN
                RAISE EXCEPTION 'Controlled document identity and creation provenance are immutable';
            END IF;
            version_changed := NEW.current_version IS DISTINCT FROM OLD.current_version;
            IF NEW.status NOT IN ('draft', 'active', 'obsolete') THEN
                RAISE EXCEPTION 'Invalid controlled document status';
            END IF;
            IF NEW.status IS DISTINCT FROM OLD.status THEN
                IF OLD.status = 'draft' AND NEW.status = 'active' THEN
                    NULL;
                ELSIF OLD.status = 'active' AND NEW.status = 'draft' AND version_changed
                    AND NOT EXISTS (
                        SELECT 1 FROM document_retirement_requests
                        WHERE document_id = OLD.id AND status = 'pending'
                    ) THEN
                    NULL;
                ELSIF OLD.status = 'active' AND NEW.status = 'obsolete'
                    AND EXISTS (
                        SELECT 1 FROM document_retirement_requests
                        WHERE document_id = OLD.id AND status = 'approved'
                    ) THEN
                    NULL;
                ELSE
                    RAISE EXCEPTION 'Invalid controlled document lifecycle transition';
                END IF;
            END IF;
            IF OLD.status = 'obsolete' AND NEW.status <> 'obsolete' THEN
                RAISE EXCEPTION 'Obsolete controlled documents cannot be reactivated';
            END IF;
            IF version_changed AND (NEW.status <> 'draft' OR btrim(NEW.current_version) = ''
                                    OR NEW.current_version = OLD.current_version) THEN
                RAISE EXCEPTION 'A new controlled document version must return the document to draft';
            END IF;
            RETURN NEW;
        END;
        $$;
    """)


def downgrade() -> None:
    op.execute("""
        DO $downgrade$
        BEGIN
            IF EXISTS (SELECT 1 FROM document_retirement_requests)
               OR EXISTS (SELECT 1 FROM controlled_documents WHERE status = 'obsolete') THEN
                RAISE EXCEPTION 'Cannot downgrade controlled-document retirement while retirement evidence or obsolete documents exist; preserve the regulated audit trail';
            END IF;
        END;
        $downgrade$
    """)
    op.execute("DROP TRIGGER IF EXISTS trg_test_task_active_controlled_method ON test_tasks")
    op.execute("DROP FUNCTION IF EXISTS guard_new_test_task_active_method()")
    op.execute("DROP TRIGGER IF EXISTS trg_apply_document_retirement_approval ON document_retirement_requests")
    op.execute("DROP FUNCTION IF EXISTS apply_document_retirement_approval()")
    op.execute("DROP TRIGGER IF EXISTS trg_document_retirement_request_guard ON document_retirement_requests")
    op.execute("DROP FUNCTION IF EXISTS guard_document_retirement_request()")
    # document_retirement_requests and its indexes are part of the 0001
    # baseline schema. This revision only adds lifecycle guards; its downgrade
    # must not delete baseline data or schema owned by the initial revision.
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_controlled_document_update()
        RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE version_changed boolean;
        BEGIN
            IF (to_jsonb(NEW) - ARRAY['status', 'current_version'])
               IS DISTINCT FROM
               (to_jsonb(OLD) - ARRAY['status', 'current_version']) THEN
                RAISE EXCEPTION 'Controlled document identity and creation provenance are immutable';
            END IF;
            version_changed := NEW.current_version IS DISTINCT FROM OLD.current_version;
            IF NEW.status NOT IN ('draft', 'active') THEN
                RAISE EXCEPTION 'Controlled document status must remain draft or active';
            END IF;
            IF NEW.status IS DISTINCT FROM OLD.status THEN
                IF OLD.status = 'draft' AND NEW.status = 'active' THEN
                    NULL;
                ELSIF OLD.status = 'active' AND NEW.status = 'draft' AND version_changed THEN
                    NULL;
                ELSE
                    RAISE EXCEPTION 'Invalid controlled document lifecycle transition';
                END IF;
            END IF;
            IF version_changed AND (NEW.status <> 'draft' OR btrim(NEW.current_version) = ''
                                    OR NEW.current_version = OLD.current_version) THEN
                RAISE EXCEPTION 'A new controlled document version must return the document to draft';
            END IF;
            RETURN NEW;
        END;
        $$;
    """)
