"""Add append-only PT/ILC strategy review events."""
from alembic import op

revision = "0222_ptilc_strategy_review_events"
down_revision = "0221_ptilc_risk_based_participation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
      CREATE OR REPLACE FUNCTION validate_ptilc_event_insert() RETURNS trigger LANGUAGE plpgsql AS $function$
      DECLARE actor_active boolean;
      DECLARE evidence_row record;
      DECLARE program_creator integer;
      DECLARE program_planned_at timestamptz;
      DECLARE review_due timestamptz;
      DECLARE frequency integer;
      BEGIN
        IF NEW.event_type NOT IN ('planned','evidence_file_uploaded','result_submitted','result_corrected',
             'provider_report_received','strategy_reviewed','evaluated','reviewed','nc_link_required','nc_linked','closed')
           OR length(trim(NEW.notes)) < 5 OR jsonb_typeof(NEW.event_data) <> 'object'
           OR NEW.occurred_at > now() THEN
          RAISE EXCEPTION 'PT/ILC event data is invalid';
        END IF;
        IF NEW.event_type='provider_report_received' THEN
          IF jsonb_typeof(NEW.event_data->'evidence_file_id') <> 'number'
             OR COALESCE(NEW.event_data->>'evidence_file_id','') !~ '^[0-9]+$'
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
        IF NEW.event_type='strategy_reviewed' THEN
          IF NEW.event_data->>'risk_level' IS NULL
             OR NEW.event_data->>'risk_level' NOT IN ('low','medium','high')
             OR length(trim(COALESCE(NEW.event_data->>'participation_rationale',''))) < 20
             OR COALESCE(NEW.event_data->>'participation_frequency_months','') !~ '^[0-9]+$'
             OR length(trim(COALESCE(NEW.event_data->>'interim_monitoring_plan',''))) < 20
             OR COALESCE(NEW.event_data->>'strategy_review_due_at','') = ''
             OR NOT (right(NEW.event_data->>'strategy_review_due_at',1)='Z'
               OR right(NEW.event_data->>'strategy_review_due_at',6) SIMILAR TO '[+-][0-9][0-9]:[0-9][0-9]') THEN
            RAISE EXCEPTION 'PT/ILC strategy review fields are incomplete';
          END IF;
          frequency := (NEW.event_data->>'participation_frequency_months')::integer;
          review_due := (NEW.event_data->>'strategy_review_due_at')::timestamptz;
          IF frequency NOT BETWEEN 1 AND 60 OR review_due <= now() THEN
            RAISE EXCEPTION 'PT/ILC strategy review frequency or due date is invalid';
          END IF;
          SELECT created_by, planned_at INTO program_creator, program_planned_at FROM proficiency_testing_programs
            WHERE id=NEW.program_id FOR UPDATE;
          IF NOT FOUND THEN
            RAISE EXCEPTION 'PT/ILC program does not exist for strategy review';
          END IF;
          IF program_creator=NEW.actor_user_id THEN
            RAISE EXCEPTION 'PT/ILC strategy review must be completed by someone other than the plan creator';
          END IF;
          IF review_due <= program_planned_at THEN
            RAISE EXCEPTION 'PT/ILC strategy review due date must follow the planned date';
          END IF;
        END IF;
        SELECT is_active INTO actor_active FROM users WHERE id=NEW.actor_user_id FOR UPDATE;
        IF COALESCE(actor_active,false)=false THEN
          RAISE EXCEPTION 'PT/ILC event actor must be active';
        END IF;
        RETURN NEW;
      END;
      $function$
    """)


def downgrade() -> None:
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
             OR COALESCE(NEW.event_data->>'evidence_file_id','') !~ '^[0-9]+$'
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
        IF COALESCE(actor_active,false)=false THEN
          RAISE EXCEPTION 'PT/ILC event actor must be active';
        END IF;
        RETURN NEW;
      END;
      $function$
    """)
 THEN
            RAISE EXCEPTION 'PT/ILC strategy review fields are incomplete';
          END IF;
          frequency := (NEW.event_data->>'participation_frequency_months')::integer;
          review_due := (NEW.event_data->>'strategy_review_due_at')::timestamptz;
          IF frequency NOT BETWEEN 1 AND 60 OR review_due <= now() THEN
            RAISE EXCEPTION 'PT/ILC strategy review frequency or due date is invalid';
          END IF;
          SELECT created_by INTO program_creator FROM proficiency_testing_programs
            WHERE id=NEW.program_id FOR UPDATE;
          IF NOT FOUND OR program_creator=NEW.actor_user_id THEN
            RAISE EXCEPTION 'PT/ILC strategy review must be completed by someone other than the plan creator';
          END IF;
        END IF;
        SELECT is_active INTO actor_active FROM users WHERE id=NEW.actor_user_id FOR UPDATE;
        IF COALESCE(actor_active,false)=false THEN
          RAISE EXCEPTION 'PT/ILC event actor must be active';
        END IF;
        RETURN NEW;
      END;
      $function$
    """)


def downgrade() -> None:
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
             OR COALESCE(NEW.event_data->>'evidence_file_id','') !~ '^[0-9]+$'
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
        IF COALESCE(actor_active,false)=false THEN
          RAISE EXCEPTION 'PT/ILC event actor must be active';
        END IF;
        RETURN NEW;
      END;
      $function$
    """)
