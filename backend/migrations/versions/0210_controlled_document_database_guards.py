"""Protect controlled document identity and version evidence from direct SQL mutation."""

from alembic import op

revision = "0210_controlled_document_database_guards"
down_revision = "0209_opto_dispute_evidence_guards"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE FUNCTION guard_controlled_document_delete()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'Controlled documents cannot be deleted; retire or supersede them';
        END;
        $$;
    """)

    op.execute("""
        CREATE FUNCTION guard_controlled_document_update()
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
    op.execute("""
        CREATE TRIGGER trg_controlled_documents_guard_update
        BEFORE UPDATE ON controlled_documents
        FOR EACH ROW EXECUTE FUNCTION guard_controlled_document_update();
    """)
    op.execute("""
        CREATE TRIGGER trg_controlled_documents_no_delete
        BEFORE DELETE ON controlled_documents
        FOR EACH ROW EXECUTE FUNCTION guard_controlled_document_delete();
    """)

    op.execute("""
        CREATE FUNCTION verify_controlled_document_activation()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF NEW.status = 'active' AND OLD.status IS DISTINCT FROM NEW.status
               AND NOT EXISTS (
                    SELECT 1 FROM document_versions
                    WHERE document_id = NEW.id AND version = NEW.current_version AND status = 'approved'
               ) THEN
                RAISE EXCEPTION 'A controlled document can only activate an approved current version';
            END IF;
            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE CONSTRAINT TRIGGER trg_controlled_documents_activation_approved
        AFTER UPDATE ON controlled_documents
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW EXECUTE FUNCTION verify_controlled_document_activation();
    """)
    op.execute("""
        CREATE FUNCTION guard_document_version_mutation()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Controlled document version history cannot be deleted';
            END IF;
            IF (to_jsonb(NEW) - ARRAY['status', 'approved_by', 'approved_at'])
               IS DISTINCT FROM
               (to_jsonb(OLD) - ARRAY['status', 'approved_by', 'approved_at']) THEN
                RAISE EXCEPTION 'Controlled document version content and identity are immutable';
            END IF;
            IF OLD.status <> 'draft' OR NEW.status <> 'approved'
               OR NEW.approved_by IS NULL OR NEW.approved_at IS NULL
               OR NEW.approved_by = OLD.created_by
               OR NEW.approved_at < OLD.created_at
               OR NEW.approved_at > now() THEN
                RAISE EXCEPTION 'Only an independently approved current draft version may transition to approved';
            END IF;
            IF NOT EXISTS (
                SELECT 1 FROM controlled_documents
                WHERE id = NEW.document_id AND current_version = NEW.version
            ) THEN
                RAISE EXCEPTION 'Only the current controlled document version can be approved';
            END IF;
            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_document_versions_immutable
        BEFORE UPDATE OR DELETE ON document_versions
        FOR EACH ROW EXECUTE FUNCTION guard_document_version_mutation();
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_document_versions_immutable ON document_versions")
    op.execute("DROP FUNCTION IF EXISTS guard_document_version_mutation()")
    op.execute("DROP TRIGGER IF EXISTS trg_controlled_documents_activation_approved ON controlled_documents")
    op.execute("DROP FUNCTION IF EXISTS verify_controlled_document_activation()")
    op.execute("DROP TRIGGER IF EXISTS trg_controlled_documents_guard_update ON controlled_documents")
    op.execute("DROP FUNCTION IF EXISTS guard_controlled_document_update()")
    op.execute("DROP TRIGGER IF EXISTS trg_controlled_documents_no_delete ON controlled_documents")
    op.execute("DROP FUNCTION IF EXISTS guard_controlled_document_delete()")
