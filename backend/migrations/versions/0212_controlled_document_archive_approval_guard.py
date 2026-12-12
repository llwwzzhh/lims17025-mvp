"""Require immutable PDF evidence before controlled document approval or activation."""

from alembic import op

revision = "0212_controlled_document_archive_approval_guard"
down_revision = "0211_document_version_file_archive"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE FUNCTION verify_document_version_pdf_archive()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF NEW.status = 'approved'
               AND NOT EXISTS (
                    SELECT 1 FROM document_version_files
                    WHERE document_version_id = NEW.id
               ) THEN
                RAISE EXCEPTION 'A controlled document version requires an archived PDF before approval';
            END IF;
            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE CONSTRAINT TRIGGER trg_document_version_pdf_archive_required
        AFTER INSERT OR UPDATE ON document_versions
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW EXECUTE FUNCTION verify_document_version_pdf_archive();
    """)
    op.execute("""
        CREATE FUNCTION verify_active_document_pdf_archive()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF NEW.status = 'active'
               AND NOT EXISTS (
                    SELECT 1
                    FROM document_versions v
                    JOIN document_version_files f ON f.document_version_id = v.id
                    WHERE v.document_id = NEW.id
                      AND v.version = NEW.current_version
                      AND v.status = 'approved'
               ) THEN
                RAISE EXCEPTION 'An active controlled document requires an approved current version with an archived PDF';
            END IF;
            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE CONSTRAINT TRIGGER trg_active_document_pdf_archive_required
        AFTER INSERT OR UPDATE ON controlled_documents
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW EXECUTE FUNCTION verify_active_document_pdf_archive();
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_active_document_pdf_archive_required ON controlled_documents")
    op.execute("DROP FUNCTION IF EXISTS verify_active_document_pdf_archive()")
    op.execute("DROP TRIGGER IF EXISTS trg_document_version_pdf_archive_required ON document_versions")
    op.execute("DROP FUNCTION IF EXISTS verify_document_version_pdf_archive()")
