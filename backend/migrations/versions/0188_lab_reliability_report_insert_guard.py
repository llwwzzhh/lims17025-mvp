"""Validate independent-laboratory reliability report creation and revision links in PostgreSQL."""

from alembic import op

revision = "0188_lab_reliability_report_insert_guard"
down_revision = "0187_lab_reliability_correction_database_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_lab_reliability_report_insert()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            predecessor RECORD;
            revision_data JSONB;
        BEGIN
            IF NEW.status <> 'draft'
               OR NEW.technical_reviewed_by IS NOT NULL
               OR NEW.technical_reviewed_at IS NOT NULL
               OR NEW.approved_by IS NOT NULL
               OR NEW.approved_at IS NOT NULL
               OR NEW.snapshot_sha256 !~ '^[0-9a-f]{64}$' THEN
                RAISE EXCEPTION 'Reliability report must be created as an unreviewed draft with a valid snapshot hash';
            END IF;

            IF NEW.supersedes_report_id IS NULL THEN
                IF NEW.version <> 1 OR NEW.revision_reason IS NOT NULL
                   OR EXISTS (
                        SELECT 1 FROM laboratory_reliability_reports
                         WHERE report_code = NEW.report_code
                    ) THEN
                    RAISE EXCEPTION 'An original reliability report must be version 1 without a predecessor or revision reason';
                END IF;

                IF NOT EXISTS (
                    SELECT 1 FROM laboratory_reliability_studies
                     WHERE id = NEW.study_id AND status = 'completed'
                ) THEN
                    RAISE EXCEPTION 'An original reliability report requires a completed study';
                END IF;

                IF NEW.content::jsonb ? 'revision' THEN
                    RAISE EXCEPTION 'An original reliability report cannot contain revision metadata';
                END IF;
                RETURN NEW;
            END IF;

            SELECT id, report_code, version, study_id, status, snapshot_sha256
              INTO predecessor
              FROM laboratory_reliability_reports
             WHERE id = NEW.supersedes_report_id
             FOR UPDATE;

            IF NOT FOUND OR predecessor.status <> 'approved'
               OR predecessor.report_code <> NEW.report_code
               OR predecessor.study_id <> NEW.study_id
               OR NEW.version <> predecessor.version + 1
               OR NEW.revision_reason IS NULL
               OR length(btrim(NEW.revision_reason)) < 10 THEN
                RAISE EXCEPTION 'A reliability report revision must directly supersede the current approved report version';
            END IF;

            revision_data := NEW.content::jsonb->'revision';
            IF revision_data IS NULL
               OR revision_data->>'report_id' <> predecessor.id::text
               OR revision_data->>'report_code' <> predecessor.report_code
               OR revision_data->>'version' <> predecessor.version::text
               OR revision_data->>'reason' <> NEW.revision_reason
               OR revision_data->>'previous_snapshot_sha256' <> predecessor.snapshot_sha256
               OR revision_data->>'revision_scope' NOT IN ('metadata_only', 'controlled_data_correction')
               OR (
                    revision_data->>'revision_scope' = 'metadata_only'
                    AND revision_data->>'observation_data_changed' <> 'false'
               )
               OR (
                    revision_data->>'revision_scope' = 'controlled_data_correction'
                    AND revision_data->>'observation_data_changed' <> 'true'
               ) THEN
                RAISE EXCEPTION 'Reliability report revision metadata does not match its approved predecessor snapshot';
            END IF;

            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_lab_reliability_report_insert_guard
        BEFORE INSERT ON laboratory_reliability_reports
        FOR EACH ROW
        EXECUTE FUNCTION guard_lab_reliability_report_insert()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_lab_reliability_report_insert_guard ON laboratory_reliability_reports")
    op.execute("DROP FUNCTION IF EXISTS guard_lab_reliability_report_insert()")
