"""Classify PT/ILC archived evidence and support provider result reports."""
from alembic import op

revision = "0220_ptilc_provider_reports"
down_revision = "0219_ptilc_submission_corrections"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
      ALTER TABLE proficiency_testing_evidence_files
        ADD COLUMN evidence_type VARCHAR(30) NOT NULL DEFAULT 'result_source'
          CHECK (evidence_type IN ('result_source','correction_source','provider_report'))
    """)
    op.execute("""
      CREATE UNIQUE INDEX uq_ptilc_provider_report_file_event
        ON proficiency_testing_events(program_id, (event_data->>'evidence_file_id'))
        WHERE event_type='provider_report_received'
    """)
    op.execute("""
      CREATE OR REPLACE FUNCTION validate_ptilc_submission_archive_link() RETURNS trigger LANGUAGE plpgsql AS $function$
      DECLARE evidence_row record;
      BEGIN
        SELECT program_id, sha256, file_name, evidence_type INTO evidence_row
        FROM proficiency_testing_evidence_files WHERE id=NEW.evidence_file_id FOR UPDATE;
        IF NOT FOUND OR evidence_row.program_id <> NEW.program_id
           OR evidence_row.sha256 <> lower(NEW.evidence_sha256)
           OR evidence_row.file_name <> NEW.evidence_filename
           OR evidence_row.evidence_type NOT IN ('result_source','correction_source') THEN
          RAISE EXCEPTION 'PT/ILC submission must reference its own result or correction source evidence file';
        END IF;
        IF NEW.evidence_reference <> 'ptilc-evidence:' || NEW.evidence_file_id::text THEN
          RAISE EXCEPTION 'PT/ILC submission evidence reference must identify its archived evidence file';
        END IF;
        RETURN NEW;
      END;
      $function$
    """)
    op.execute("""
      CREATE OR REPLACE FUNCTION validate_ptilc_event_insert() RETURNS trigger LANGUAGE plpgsql AS $function$
      DECLARE actor_active boolean;
      DECLARE evidence_row record;
      BEGIN
        IF NEW.event_type NOT IN ('planned','evidence_file_uploaded','result_submitted','result_corrected',
             'provider_report_received','evaluated','reviewed','nc_link_required','nc_linked','closed')
           OR length(trim(NEW.notes)) < 5 OR jsonb_typeof(NEW.event_data) <> 'object'
           OR NEW.occurred_at > now() THEN
          RAISE EXCEPTION 'PT/ILC event data is invalid';
        END IF;
        IF NEW.event_type='provider_report_received' THEN
          IF jsonb_typeof(NEW.event_data->'evidence_file_id') <> 'number'
             OR COALESCE(NEW.event_data->>'evidence_file_id','') !~ '^[0-9]+
             OR length(trim(COALESCE(NEW.event_data->>'issued_at',''))) < 10
             OR length(trim(COALESCE(NEW.event_data->>'sha256',''))) <> 64 THEN
            RAISE EXCEPTION 'PT/ILC provider report event metadata is incomplete';
          END IF;
          SELECT program_id, evidence_type, sha256 INTO evidence_row
            FROM proficiency_testing_evidence_files
            WHERE id=(NEW.event_data->>'evidence_file_id')::integer FOR UPDATE;
          IF NOT FOUND THEN
            RAISE EXCEPTION 'PT/ILC provider report archive file does not exist';
          END IF;
          IF evidence_row.program_id <> NEW.program_id
             OR evidence_row.evidence_type <> 'provider_report'
             OR evidence_row.sha256 <> NEW.event_data->>'sha256' THEN
            RAISE EXCEPTION 'PT/ILC provider report must reference its own archived provider-report file';
          END IF;
          IF EXISTS (SELECT 1 FROM proficiency_testing_events
              WHERE program_id=NEW.program_id AND event_type='provider_report_received'
                AND event_data->>'evidence_file_id'=NEW.event_data->>'evidence_file_id') THEN
            RAISE EXCEPTION 'PT/ILC provider report file can only be registered once';
          END IF;
        END IF;
        SELECT is_active INTO actor_active FROM users WHERE id=NEW.actor_user_id FOR UPDATE;
        IF COALESCE(actor_active,false)=false THEN RAISE EXCEPTION 'PT/ILC event actor must be active'; END IF;
        RETURN NEW;
      END;
      $function$
    """)


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_ptilc_provider_report_file_event")
    op.execute("""
      CREATE OR REPLACE FUNCTION validate_ptilc_submission_archive_link() RETURNS trigger LANGUAGE plpgsql AS $function$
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
      CREATE OR REPLACE FUNCTION validate_ptilc_event_insert() RETURNS trigger LANGUAGE plpgsql AS $function$
      DECLARE actor_active boolean;
      BEGIN
        IF NEW.event_type NOT IN ('planned','evidence_file_uploaded','result_submitted','result_corrected',
             'evaluated','reviewed','nc_link_required','nc_linked','closed')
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
    op.execute("ALTER TABLE proficiency_testing_evidence_files DROP COLUMN evidence_type")

             OR length(trim(COALESCE(NEW.event_data->>'report_reference',''))) < 2
             OR length(trim(COALESCE(NEW.event_data->>'issued_at',''))) < 10
             OR length(trim(COALESCE(NEW.event_data->>'sha256',''))) <> 64 THEN
            RAISE EXCEPTION 'PT/ILC provider report event metadata is incomplete';
          END IF;
          SELECT program_id, evidence_type, sha256 INTO evidence_row
            FROM proficiency_testing_evidence_files
            WHERE id=(NEW.event_data->>'evidence_file_id')::integer FOR UPDATE;
          IF NOT FOUND THEN
            RAISE EXCEPTION 'PT/ILC provider report archive file does not exist';
          END IF;
          IF evidence_row.program_id <> NEW.program_id
             OR evidence_row.evidence_type <> 'provider_report'
             OR evidence_row.sha256 <> NEW.event_data->>'sha256' THEN
            RAISE EXCEPTION 'PT/ILC provider report must reference its own archived provider-report file';
          END IF;
          IF EXISTS (SELECT 1 FROM proficiency_testing_events
              WHERE program_id=NEW.program_id AND event_type='provider_report_received'
                AND event_data->>'evidence_file_id'=NEW.event_data->>'evidence_file_id') THEN
            RAISE EXCEPTION 'PT/ILC provider report file can only be registered once';
          END IF;
        END IF;
        SELECT is_active INTO actor_active FROM users WHERE id=NEW.actor_user_id FOR UPDATE;
        IF COALESCE(actor_active,false)=false THEN RAISE EXCEPTION 'PT/ILC event actor must be active'; END IF;
        RETURN NEW;
      END;
      $function$
    """)


def downgrade() -> None:
    op.execute("""
      CREATE OR REPLACE FUNCTION validate_ptilc_submission_archive_link() RETURNS trigger LANGUAGE plpgsql AS $function$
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
      CREATE OR REPLACE FUNCTION validate_ptilc_event_insert() RETURNS trigger LANGUAGE plpgsql AS $function$
      DECLARE actor_active boolean;
      BEGIN
        IF NEW.event_type NOT IN ('planned','evidence_file_uploaded','result_submitted','result_corrected',
             'evaluated','reviewed','nc_link_required','nc_linked','closed')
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
    op.execute("ALTER TABLE proficiency_testing_evidence_files DROP COLUMN evidence_type")
