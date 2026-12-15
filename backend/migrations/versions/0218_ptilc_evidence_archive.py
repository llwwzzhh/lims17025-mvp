"""Add immutable, content-addressed PT/ILC evidence archive."""
from alembic import op

revision = "0218_ptilc_evidence_archive"
down_revision = "0217_proficiency_testing_ilc"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
      CREATE TABLE proficiency_testing_evidence_files (
        id SERIAL PRIMARY KEY,
        program_id INTEGER NOT NULL REFERENCES proficiency_testing_programs(id) ON DELETE RESTRICT,
        storage_key VARCHAR(64) NOT NULL UNIQUE CHECK (storage_key ~ '^[a-f0-9]{32}$'),
        file_name VARCHAR(240) NOT NULL CHECK (length(trim(file_name)) > 0),
        content_type VARCHAR(120) NOT NULL,
        size_bytes INTEGER NOT NULL CHECK (size_bytes > 0),
        sha256 VARCHAR(64) NOT NULL CHECK (sha256 ~ '^[a-f0-9]{64}$'),
        uploaded_by INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
        uploaded_at TIMESTAMPTZ NOT NULL DEFAULT now()
      )
    """)
    op.execute("""
      CREATE OR REPLACE FUNCTION validate_ptilc_event_insert() RETURNS trigger LANGUAGE plpgsql AS $function$
      DECLARE actor_active boolean;
      BEGIN
        IF NEW.event_type NOT IN ('planned','evidence_file_uploaded','result_submitted','evaluated','reviewed','nc_link_required','nc_linked','closed')
           OR length(trim(NEW.notes)) < 5 OR jsonb_typeof(NEW.event_data) <> 'object'
           OR NEW.occurred_at > now() THEN
          RAISE EXCEPTION 'PT/ILC event data is invalid';
        END IF;
        SELECT is_active INTO actor_active FROM users WHERE id=NEW.actor_user_id FOR UPDATE;
        IF COALESCE(actor_active,false)=false THEN RAISE EXCEPTION 'PT/ILC event actor must be active'; END IF;
        RETURN NEW;
      END;
      $function$
    """)
    op.execute("CREATE INDEX ix_ptilc_evidence_files_program_id ON proficiency_testing_evidence_files(program_id)")
    op.execute("""
      ALTER TABLE proficiency_testing_submissions
      ADD COLUMN evidence_file_id INTEGER REFERENCES proficiency_testing_evidence_files(id) ON DELETE RESTRICT
    """)
    op.execute("""
      CREATE FUNCTION validate_ptilc_submission_archive_link() RETURNS trigger LANGUAGE plpgsql AS $function$
      DECLARE evidence_row record;
      BEGIN
        SELECT program_id, sha256, file_name INTO evidence_row
        FROM proficiency_testing_evidence_files WHERE id=NEW.evidence_file_id FOR UPDATE;
        IF NOT FOUND OR evidence_row.program_id <> NEW.program_id
           OR evidence_row.sha256 <> lower(NEW.evidence_sha256)
           OR evidence_row.file_name <> NEW.evidence_filename THEN
          RAISE EXCEPTION 'PT/ILC submission must reference its own archived evidence file and matching server digest';
        END IF;
        IF NEW.evidence_reference <> 'ptilc-evidence:' || NEW.evidence_file_id::text THEN
          RAISE EXCEPTION 'PT/ILC submission evidence reference must identify its archived evidence file';
        END IF;
        RETURN NEW;
      END;
      $function$
    """)
    op.execute("""
      CREATE TRIGGER trg_ptilc_submission_archive_link
      BEFORE INSERT ON proficiency_testing_submissions
      FOR EACH ROW EXECUTE FUNCTION validate_ptilc_submission_archive_link()
    """)
    op.execute("""
      CREATE FUNCTION guard_ptilc_evidence_file_mutation() RETURNS trigger LANGUAGE plpgsql AS $function$
      BEGIN RAISE EXCEPTION 'PT/ILC archived evidence files are immutable'; END;
      $function$
    """)
    op.execute("""
      CREATE TRIGGER trg_ptilc_evidence_file_immutable
      BEFORE UPDATE OR DELETE ON proficiency_testing_evidence_files
      FOR EACH ROW EXECUTE FUNCTION guard_ptilc_evidence_file_mutation()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_ptilc_evidence_file_immutable ON proficiency_testing_evidence_files")
    op.execute("DROP FUNCTION IF EXISTS guard_ptilc_evidence_file_mutation()")
    op.execute("DROP TRIGGER IF EXISTS trg_ptilc_submission_archive_link ON proficiency_testing_submissions")
    op.execute("DROP FUNCTION IF EXISTS validate_ptilc_submission_archive_link()")
    op.execute("ALTER TABLE proficiency_testing_submissions DROP COLUMN IF EXISTS evidence_file_id")
    op.execute("DROP TABLE IF EXISTS proficiency_testing_evidence_files")
    op.execute("""
      CREATE OR REPLACE FUNCTION validate_ptilc_event_insert() RETURNS trigger LANGUAGE plpgsql AS $function$
      DECLARE actor_active boolean;
      BEGIN
        IF NEW.event_type NOT IN ('planned','result_submitted','evaluated','reviewed','nc_link_required','nc_linked')
           OR length(trim(NEW.notes)) < 5 OR jsonb_typeof(NEW.event_data) <> 'object'
           OR NEW.occurred_at > now() THEN
          RAISE EXCEPTION 'PT/ILC event data is invalid';
        END IF;
        SELECT is_active INTO actor_active FROM users WHERE id=NEW.actor_user_id FOR UPDATE;
        IF COALESCE(actor_active,false)=false THEN RAISE EXCEPTION 'PT/ILC event actor must be active'; END IF;
        RETURN NEW;
      END;
      $function$
    """)
