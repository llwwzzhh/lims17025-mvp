"""Add append-only, superseding PT/ILC result corrections."""
from alembic import op

revision = "0219_ptilc_submission_corrections"
down_revision = "0218_ptilc_evidence_archive"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
      ALTER TABLE proficiency_testing_submissions
        DROP CONSTRAINT IF EXISTS uq_ptilc_program_submission,
        ADD COLUMN supersedes_submission_id INTEGER
          REFERENCES proficiency_testing_submissions(id) ON DELETE RESTRICT,
        ADD COLUMN correction_reason TEXT
    """)
    op.execute("""
      CREATE UNIQUE INDEX uq_ptilc_root_submission_per_program
        ON proficiency_testing_submissions(program_id)
        WHERE supersedes_submission_id IS NULL
    """)
    op.execute("""
      CREATE UNIQUE INDEX uq_ptilc_single_successor_per_submission
        ON proficiency_testing_submissions(supersedes_submission_id)
        WHERE supersedes_submission_id IS NOT NULL
    """)
    op.execute("""
      ALTER TABLE proficiency_testing_submissions
        ADD CONSTRAINT ck_ptilc_correction_reason
        CHECK ((supersedes_submission_id IS NULL AND correction_reason IS NULL)
          OR (supersedes_submission_id IS NOT NULL AND length(trim(correction_reason)) >= 20))
    """)
    op.execute("""
      CREATE OR REPLACE FUNCTION validate_ptilc_submission_insert() RETURNS trigger LANGUAGE plpgsql AS $function$
      DECLARE program_row record;
      DECLARE actor_active boolean;
      DECLARE parent_row record;
      BEGIN
        SELECT status, due_at INTO program_row FROM proficiency_testing_programs
          WHERE id=NEW.program_id FOR UPDATE;
        IF NOT FOUND THEN RAISE EXCEPTION 'PT/ILC program does not exist'; END IF;
        IF NEW.supersedes_submission_id IS NULL THEN
          IF program_row.status NOT IN ('planned','in_progress') OR program_row.due_at < now() THEN
            RAISE EXCEPTION 'Initial PT/ILC result submission is not permitted for this program or after its deadline';
          END IF;
        ELSE
          SELECT id, program_id, submitted_by INTO parent_row
            FROM proficiency_testing_submissions WHERE id=NEW.supersedes_submission_id FOR UPDATE;
          IF NOT FOUND THEN
            RAISE EXCEPTION 'PT/ILC correction parent submission does not exist';
          END IF;
          IF parent_row.program_id <> NEW.program_id OR parent_row.id >= NEW.id
             OR program_row.status NOT IN ('submitted','evaluated')
             OR length(trim(COALESCE(NEW.correction_reason,''))) < 20
             OR EXISTS (SELECT 1 FROM proficiency_testing_submissions
                        WHERE supersedes_submission_id=NEW.supersedes_submission_id) THEN
            RAISE EXCEPTION 'PT/ILC correction must supersede the current same-program submission with a reason';
          END IF;
        END IF;
        IF NEW.evidence_sha256 !~ '^[a-fA-F0-9]{64}$'
           OR length(trim(NEW.evidence_filename))=0
           OR length(trim(NEW.evidence_reference))=0
           OR length(trim(NEW.result_note)) < 5 THEN
          RAISE EXCEPTION 'PT/ILC submission requires source-file digest, archive reference and substantive note';
        END IF;
        SELECT is_active INTO actor_active FROM users WHERE id=NEW.submitted_by FOR UPDATE;
        IF COALESCE(actor_active,false)=false THEN RAISE EXCEPTION 'PT/ILC submitter must be active'; END IF;
        RETURN NEW;
      END;
      $function$
    """)
    op.execute("""
      CREATE OR REPLACE FUNCTION validate_ptilc_evaluation_insert() RETURNS trigger LANGUAGE plpgsql AS $function$
      DECLARE submission_row record;
      DECLARE actor_active boolean;
      DECLARE z double precision;
      DECLARE good_band double precision;
      DECLARE warning_band double precision;
      DECLARE expected_outcome varchar(24);
      BEGIN
        SELECT s.submitted_by, s.result_value, s.program_id, p.evaluation_criteria
          INTO submission_row
          FROM proficiency_testing_submissions s
          JOIN proficiency_testing_programs p ON p.id=s.program_id
          WHERE s.id=NEW.submission_id FOR UPDATE OF s, p;
        IF NOT FOUND OR submission_row.program_id <> NEW.program_id
           OR EXISTS (SELECT 1 FROM proficiency_testing_submissions
                      WHERE supersedes_submission_id=NEW.submission_id) THEN
          RAISE EXCEPTION 'PT/ILC evaluation must reference the current same-program submission';
        END IF;
        IF submission_row.submitted_by=NEW.evaluated_by THEN
          RAISE EXCEPTION 'PT/ILC evaluator cannot be the result submitter';
        END IF;
        IF NEW.provider_criteria <> submission_row.evaluation_criteria THEN
          RAISE EXCEPTION 'PT/ILC evaluation must use frozen provider criteria from the program';
        END IF;
        IF jsonb_typeof(NEW.provider_criteria->'z_score_bands') <> 'object'
           OR NOT (NEW.provider_criteria->'z_score_bands' ? 'satisfactory')
           OR NOT (NEW.provider_criteria->'z_score_bands' ? 'warning') THEN
          RAISE EXCEPTION 'Provider z-score bands are required';
        END IF;
        good_band := (NEW.provider_criteria->'z_score_bands'->>'satisfactory')::double precision;
        warning_band := (NEW.provider_criteria->'z_score_bands'->>'warning')::double precision;
        IF good_band <= 0 OR warning_band <= good_band
           OR good_band IN ('NaN'::float8,'Infinity'::float8,'-Infinity'::float8)
           OR warning_band IN ('NaN'::float8,'Infinity'::float8,'-Infinity'::float8) THEN
          RAISE EXCEPTION 'Provider z-score thresholds are invalid';
        END IF;
        z := (submission_row.result_value - NEW.assigned_value) / NEW.proficiency_sd;
        IF abs(z - NEW.score) > 0.000000001 THEN
          RAISE EXCEPTION 'PT/ILC z-score does not match source result and provider assigned value';
        END IF;
        expected_outcome := CASE WHEN abs(z) <= good_band THEN 'satisfactory'
          WHEN abs(z) < warning_band THEN 'warning' ELSE 'unsatisfactory' END;
        IF NEW.outcome <> expected_outcome THEN
          RAISE EXCEPTION 'PT/ILC outcome does not match provider z-score bands';
        END IF;
        SELECT is_active INTO actor_active FROM users WHERE id=NEW.evaluated_by FOR UPDATE;
        IF COALESCE(actor_active,false)=false THEN RAISE EXCEPTION 'PT/ILC evaluator must be active'; END IF;
        RETURN NEW;
      END;
      $function$
    """)
    op.execute("""
      CREATE OR REPLACE FUNCTION guard_ptilc_program_mutation() RETURNS trigger LANGUAGE plpgsql AS $function$
      DECLARE transition_allowed boolean := false;
      BEGIN
        IF TG_OP='DELETE' THEN RAISE EXCEPTION 'PT/ILC programs cannot be deleted'; END IF;
        IF (to_jsonb(NEW)-'status') <> (to_jsonb(OLD)-'status') THEN
          RAISE EXCEPTION 'PT/ILC program details are immutable; only governed status transitions are allowed';
        END IF;
        IF NEW.status = OLD.status THEN RETURN NEW; END IF;
        transition_allowed :=
          (OLD.status='planned' AND NEW.status IN ('in_progress','submitted','closed')) OR
          (OLD.status='in_progress' AND NEW.status IN ('submitted','closed')) OR
          (OLD.status='submitted' AND NEW.status IN ('evaluated','closed')) OR
          (OLD.status='evaluated' AND NEW.status='closed') OR
          (OLD.status IN ('submitted','evaluated') AND NEW.status='submitted'
            AND EXISTS (SELECT 1 FROM proficiency_testing_submissions s
              JOIN proficiency_testing_events e ON e.program_id=s.program_id
              WHERE s.program_id=NEW.id AND e.event_type='result_corrected'
                AND (e.event_data->>'new_submission_id')::integer=s.id
                AND s.supersedes_submission_id IS NOT NULL));
        IF NOT transition_allowed THEN
          RAISE EXCEPTION 'Invalid PT/ILC program status transition';
        END IF;
        IF NEW.status='closed' THEN
          IF EXISTS (
            SELECT 1 FROM proficiency_testing_submissions s
            WHERE s.program_id=NEW.id
              AND NOT EXISTS (SELECT 1 FROM proficiency_testing_submissions child
                              WHERE child.supersedes_submission_id=s.id)
              AND NOT EXISTS (SELECT 1 FROM proficiency_testing_evaluations e
                              WHERE e.submission_id=s.id)
          ) THEN
            RAISE EXCEPTION 'PT/ILC round cannot close with an unevaluated current submission';
          END IF;
          IF EXISTS (
            SELECT 1 FROM proficiency_testing_evaluations e
            JOIN proficiency_testing_submissions s ON s.id=e.submission_id
            WHERE s.program_id=NEW.id
              AND NOT EXISTS (SELECT 1 FROM proficiency_testing_submissions child
                              WHERE child.supersedes_submission_id=s.id)
              AND NOT EXISTS (SELECT 1 FROM proficiency_testing_reviews r WHERE r.evaluation_id=e.id)
          ) THEN
            RAISE EXCEPTION 'PT/ILC round cannot close with an unreviewed current evaluation';
          END IF;
          IF EXISTS (
            SELECT 1 FROM proficiency_testing_evaluations e
            JOIN proficiency_testing_submissions s ON s.id=e.submission_id
            WHERE s.program_id=NEW.id AND e.outcome='unsatisfactory'
              AND NOT EXISTS (SELECT 1 FROM proficiency_testing_submissions child
                              WHERE child.supersedes_submission_id=s.id)
              AND NOT EXISTS (SELECT 1 FROM proficiency_testing_nc_links n WHERE n.evaluation_id=e.id)
          ) THEN
            RAISE EXCEPTION 'PT/ILC round cannot close with an unlinked unsatisfactory current result';
          END IF;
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


def downgrade() -> None:
    op.execute("""
      DO $function$
      BEGIN
        IF EXISTS (SELECT 1 FROM proficiency_testing_submissions WHERE supersedes_submission_id IS NOT NULL) THEN
          RAISE EXCEPTION 'Cannot downgrade PT/ILC correction history: superseding submissions must be retained';
        END IF;
      END;
      $function$;
    """)
    op.execute("""
      CREATE OR REPLACE FUNCTION guard_ptilc_program_mutation() RETURNS trigger LANGUAGE plpgsql AS $function$
      DECLARE transition_allowed boolean := false;
      BEGIN
        IF TG_OP='DELETE' THEN RAISE EXCEPTION 'PT/ILC programs cannot be deleted'; END IF;
        IF (to_jsonb(NEW)-'status') <> (to_jsonb(OLD)-'status') THEN
          RAISE EXCEPTION 'PT/ILC program details are immutable; only governed status transitions are allowed';
        END IF;
        IF NEW.status = OLD.status THEN RETURN NEW; END IF;
        transition_allowed :=
          (OLD.status='planned' AND NEW.status IN ('in_progress','submitted','closed')) OR
          (OLD.status='in_progress' AND NEW.status IN ('submitted','closed')) OR
          (OLD.status='submitted' AND NEW.status IN ('evaluated','closed')) OR
          (OLD.status='evaluated' AND NEW.status='closed');
        IF NOT transition_allowed THEN RAISE EXCEPTION 'Invalid PT/ILC program status transition'; END IF;
        RETURN NEW;
      END;
      $function$
    """)
    op.execute("""
      CREATE OR REPLACE FUNCTION validate_ptilc_submission_insert() RETURNS trigger LANGUAGE plpgsql AS $function$
      DECLARE program_row record;
      DECLARE actor_active boolean;
      BEGIN
        SELECT status, due_at INTO program_row FROM proficiency_testing_programs
          WHERE id=NEW.program_id FOR UPDATE;
        IF NOT FOUND OR program_row.status NOT IN ('planned','in_progress') OR program_row.due_at < now() THEN
          RAISE EXCEPTION 'PT/ILC result submission is not permitted for this program or after its deadline';
        END IF;
        IF NEW.evidence_sha256 !~ '^[a-fA-F0-9]{64}$'
           OR length(trim(NEW.evidence_filename))=0 OR length(trim(NEW.evidence_reference))=0
           OR length(trim(NEW.result_note)) < 5 THEN
          RAISE EXCEPTION 'PT/ILC submission requires source-file digest, archive reference and substantive note';
        END IF;
        SELECT is_active INTO actor_active FROM users WHERE id=NEW.submitted_by FOR UPDATE;
        IF COALESCE(actor_active,false)=false THEN RAISE EXCEPTION 'PT/ILC submitter must be active'; END IF;
        RETURN NEW;
      END;
      $function$
    """)
    op.execute("""
      CREATE OR REPLACE FUNCTION validate_ptilc_evaluation_insert() RETURNS trigger LANGUAGE plpgsql AS $function$
      DECLARE submission_row record;
      DECLARE actor_active boolean;
      DECLARE z double precision;
      DECLARE good_band double precision;
      DECLARE warning_band double precision;
      DECLARE expected_outcome varchar(24);
      BEGIN
        SELECT s.submitted_by, s.result_value, s.program_id, p.evaluation_criteria
          INTO submission_row
          FROM proficiency_testing_submissions s
          JOIN proficiency_testing_programs p ON p.id=s.program_id
          WHERE s.id=NEW.submission_id FOR UPDATE OF s, p;
        IF NOT FOUND OR submission_row.program_id <> NEW.program_id THEN
          RAISE EXCEPTION 'PT/ILC evaluation must reference a submission from the same program';
        END IF;
        IF submission_row.submitted_by=NEW.evaluated_by THEN
          RAISE EXCEPTION 'PT/ILC evaluator cannot be the result submitter';
        END IF;
        IF NEW.provider_criteria <> submission_row.evaluation_criteria THEN
          RAISE EXCEPTION 'PT/ILC evaluation must use frozen provider criteria from the program';
        END IF;
        IF jsonb_typeof(NEW.provider_criteria->'z_score_bands') <> 'object'
           OR NOT (NEW.provider_criteria->'z_score_bands' ? 'satisfactory')
           OR NOT (NEW.provider_criteria->'z_score_bands' ? 'warning') THEN
          RAISE EXCEPTION 'Provider z-score bands are required';
        END IF;
        good_band := (NEW.provider_criteria->'z_score_bands'->>'satisfactory')::double precision;
        warning_band := (NEW.provider_criteria->'z_score_bands'->>'warning')::double precision;
        IF good_band <= 0 OR warning_band <= good_band
           OR good_band IN ('NaN'::float8,'Infinity'::float8,'-Infinity'::float8)
           OR warning_band IN ('NaN'::float8,'Infinity'::float8,'-Infinity'::float8) THEN
          RAISE EXCEPTION 'Provider z-score thresholds are invalid';
        END IF;
        z := (submission_row.result_value - NEW.assigned_value) / NEW.proficiency_sd;
        IF abs(z - NEW.score) > 0.000000001 THEN
          RAISE EXCEPTION 'PT/ILC z-score does not match source result and provider assigned value';
        END IF;
        expected_outcome := CASE WHEN abs(z) <= good_band THEN 'satisfactory'
          WHEN abs(z) < warning_band THEN 'warning' ELSE 'unsatisfactory' END;
        IF NEW.outcome <> expected_outcome THEN
          RAISE EXCEPTION 'PT/ILC outcome does not match provider z-score bands';
        END IF;
        SELECT is_active INTO actor_active FROM users WHERE id=NEW.evaluated_by FOR UPDATE;
        IF COALESCE(actor_active,false)=false THEN RAISE EXCEPTION 'PT/ILC evaluator must be active'; END IF;
        RETURN NEW;
      END;
      $function$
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
    op.execute("""
      ALTER TABLE proficiency_testing_submissions
        DROP CONSTRAINT IF EXISTS ck_ptilc_correction_reason,
        DROP COLUMN IF EXISTS correction_reason,
        DROP COLUMN IF EXISTS supersedes_submission_id,
        ADD CONSTRAINT uq_ptilc_program_submission UNIQUE(program_id)
    """)
    op.execute("DROP INDEX IF EXISTS uq_ptilc_root_submission_per_program")
    op.execute("DROP INDEX IF EXISTS uq_ptilc_single_successor_per_submission")
