"""Validate immutable IC failure-analysis attachment metadata and open-case linkage."""

from alembic import op

revision = "0207_ic_failure_attachment_insert_guard"
down_revision = "0206_ic_reliability_observation_nc_deferred_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_ic_failure_analysis_attachment_insert()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            case_status TEXT;
            expected_media_type TEXT;
        BEGIN
            SELECT status INTO case_status
              FROM ic_failure_analysis_cases
             WHERE id = NEW.case_id
             FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'Failure-analysis attachment case does not exist';
            END IF;

            IF case_status <> 'open' THEN
                RAISE EXCEPTION 'Failure-analysis attachments can only be added to an open case';
            END IF;

            expected_media_type := CASE
                WHEN lower(NEW.original_filename) LIKE '%.pdf' THEN 'application/pdf'
                WHEN lower(NEW.original_filename) LIKE '%.png' THEN 'image/png'
                WHEN lower(NEW.original_filename) LIKE '%.jpg'
                  OR lower(NEW.original_filename) LIKE '%.jpeg' THEN 'image/jpeg'
                ELSE NULL
            END;

            IF NULLIF(BTRIM(NEW.original_filename), '') IS NULL
               OR NEW.original_filename ~ E'[\\r\\n/\\\\]'
               OR expected_media_type IS NULL
               OR NEW.media_type IS DISTINCT FROM expected_media_type
               OR NEW.size_bytes < 1
               OR COALESCE(NEW.sha256, '') !~ '^[0-9a-f]{64}$'
               OR COALESCE(NEW.storage_key, '') !~ '^[0-9a-f]{32}$'
               OR NEW.uploaded_by IS NULL OR NEW.uploaded_at IS NULL THEN
                RAISE EXCEPTION 'Failure-analysis attachment metadata must match an accepted content-addressed file';
            END IF;

            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_ic_failure_analysis_attachment_insert_guard
        BEFORE INSERT ON ic_failure_analysis_attachments
        FOR EACH ROW
        EXECUTE FUNCTION guard_ic_failure_analysis_attachment_insert()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_ic_failure_analysis_attachment_insert_guard ON ic_failure_analysis_attachments")
    op.execute("DROP FUNCTION IF EXISTS guard_ic_failure_analysis_attachment_insert()")
