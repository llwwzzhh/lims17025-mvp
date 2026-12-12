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
        CREATE TRIGGER trg_controlled_documents_no_delete
        BEFORE DELETE ON controlled_documents
        FOR EACH ROW EXECUTE FUNCTION guard_controlled_document_delete();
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
    op.execute("DROP TRIGGER IF EXISTS trg_controlled_documents_no_delete ON controlled_documents")
    op.execute("DROP FUNCTION IF EXISTS guard_controlled_document_delete()")
