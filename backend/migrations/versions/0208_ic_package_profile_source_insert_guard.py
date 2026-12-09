"""Validate controlled source links when IC package inspection profiles are created or activated."""

from alembic import op

revision = "0208_ic_package_profile_source_insert_guard"
down_revision = "0207_ic_failure_attachment_insert_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_ic_package_profile_sources()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            item JSONB;
            method_row RECORD;
            version_row RECORD;
            criteria_doc_id INTEGER;
            criteria_doc_version TEXT;
        BEGIN
            IF TG_OP = 'INSERT' THEN
                IF NEW.status <> 'draft'
                   OR NEW.approved_by IS NOT NULL OR NEW.approved_at IS NOT NULL
                   OR NEW.created_by IS NULL OR NEW.created_at IS NULL
                   OR NULLIF(BTRIM(NEW.profile_code), '') IS NULL
                   OR NULLIF(BTRIM(NEW.revision), '') IS NULL
                   OR NULLIF(BTRIM(NEW.package_type), '') IS NULL
                   OR length(BTRIM(NEW.change_reason)) < 5 THEN
                    RAISE EXCEPTION 'IC package inspection profile must be created as a complete draft revision';
                END IF;
            END IF;

            IF TG_OP = 'INSERT' OR (OLD.status = 'draft' AND NEW.status = 'active') THEN
                IF jsonb_typeof(NEW.inspection_items::jsonb) <> 'array'
                   OR jsonb_array_length(NEW.inspection_items::jsonb) < 1 THEN
                    RAISE EXCEPTION 'IC package inspection profile requires at least one controlled inspection item';
                END IF;

                FOR item IN SELECT value FROM jsonb_array_elements(NEW.inspection_items::jsonb)
                LOOP
                    IF jsonb_typeof(item) <> 'object'
                       OR NULLIF(BTRIM(item->>'code'), '') IS NULL
                       OR NULLIF(BTRIM(item->>'name'), '') IS NULL
                       OR NULLIF(BTRIM(item->>'unit'), '') IS NULL
                       OR jsonb_typeof(item->'acceptance_criteria') <> 'object'
                       OR item->'acceptance_criteria' = '{}'::jsonb
                       OR COALESCE(item->>'criteria_document_id', '') !~ '^[1-9][0-9]*$'
                       OR NULLIF(BTRIM(item->>'criteria_document_version'), '') IS NULL THEN
                        RAISE EXCEPTION 'Every IC package profile item requires criteria and a controlled document version reference';
                    END IF;

                    criteria_doc_id := (item->>'criteria_document_id')::INTEGER;
                    criteria_doc_version := BTRIM(item->>'criteria_document_version');

                    SELECT id, status, current_version
                      INTO method_row
                      FROM controlled_documents
                     WHERE id = criteria_doc_id
                     FOR UPDATE;

                    IF NOT FOUND THEN
                        RAISE EXCEPTION 'IC package profile controlled criteria document does not exist';
                    END IF;

                    IF method_row.status <> 'active'
                       OR method_row.current_version <> criteria_doc_version THEN
                        RAISE EXCEPTION 'IC package profile criteria must reference the exact current active controlled document version';
                    END IF;

                    SELECT id, status, created_by, approved_by, approved_at
                      INTO version_row
                      FROM document_versions
                     WHERE document_versions.document_id = criteria_doc_id
                       AND document_versions.version = criteria_doc_version
                     FOR UPDATE;

                    IF NOT FOUND THEN
                        RAISE EXCEPTION 'IC package profile controlled criteria document version does not exist';
                    END IF;

                    IF version_row.status <> 'approved'
                       OR version_row.approved_by IS NULL
                       OR version_row.approved_at IS NULL
                       OR version_row.approved_by = version_row.created_by THEN
                        RAISE EXCEPTION 'IC package profile criteria requires an independently approved controlled document version';
                    END IF;
                END LOOP;
            END IF;

            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_ic_package_profile_sources_guard
        BEFORE INSERT OR UPDATE ON ic_package_inspection_profiles
        FOR EACH ROW
        EXECUTE FUNCTION guard_ic_package_profile_sources()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_ic_package_profile_sources_guard ON ic_package_inspection_profiles")
    op.execute("DROP FUNCTION IF EXISTS guard_ic_package_profile_sources()")
