"""Support provider-defined PT/ILC En-score evaluations."""
from alembic import op

revision = "0223_ptilc_en_score_evaluation"
down_revision = "0222_ptilc_strategy_review_events"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
      ALTER TABLE proficiency_testing_evaluations
        ALTER COLUMN proficiency_sd DROP NOT NULL,
        ADD COLUMN evaluation_method VARCHAR(16) NOT NULL DEFAULT 'z_score',
        ADD COLUMN lab_expanded_uncertainty DOUBLE PRECISION,
        ADD COLUMN provider_expanded_uncertainty DOUBLE PRECISION,
        ADD COLUMN common_coverage_factor DOUBLE PRECISION,
        ADD CONSTRAINT ck_ptilc_evaluation_method
          CHECK (evaluation_method IN ('z_score','en_score')),
        ADD CONSTRAINT ck_ptilc_evaluation_parameters CHECK (
          (evaluation_method='z_score'
            AND proficiency_sd IS NOT NULL AND proficiency_sd > 0
            AND lab_expanded_uncertainty IS NULL
            AND provider_expanded_uncertainty IS NULL
            AND common_coverage_factor IS NULL)
          OR
          (evaluation_method='en_score'
            AND proficiency_sd IS NULL
            AND lab_expanded_uncertainty > 0
            AND lab_expanded_uncertainty < 'Infinity'::float8
            AND provider_expanded_uncertainty > 0
            AND provider_expanded_uncertainty < 'Infinity'::float8
            AND common_coverage_factor > 0
            AND common_coverage_factor < 'Infinity'::float8)
        )
    """)
    op.execute("""
      CREATE OR REPLACE FUNCTION validate_ptilc_evaluation_insert() RETURNS trigger LANGUAGE plpgsql AS $function$
      DECLARE submission_row record;
      DECLARE actor_active boolean;
      DECLARE score_value double precision;
      DECLARE combined_uncertainty double precision;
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

        IF NEW.evaluation_method='z_score' THEN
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
          score_value := (submission_row.result_value - NEW.assigned_value) / NEW.proficiency_sd;
        ELSIF NEW.evaluation_method='en_score' THEN
          IF jsonb_typeof(NEW.provider_criteria->'en_score_bands') <> 'object'
             OR NOT (NEW.provider_criteria->'en_score_bands' ? 'satisfactory')
             OR NOT (NEW.provider_criteria->'en_score_bands' ? 'warning') THEN
            RAISE EXCEPTION 'Provider En-score bands are required';
          END IF;
          good_band := (NEW.provider_criteria->'en_score_bands'->>'satisfactory')::double precision;
          warning_band := (NEW.provider_criteria->'en_score_bands'->>'warning')::double precision;
          IF good_band <= 0 OR warning_band <= good_band
             OR good_band IN ('NaN'::float8,'Infinity'::float8,'-Infinity'::float8)
             OR warning_band IN ('NaN'::float8,'Infinity'::float8,'-Infinity'::float8) THEN
            RAISE EXCEPTION 'Provider En-score thresholds are invalid';
          END IF;
          IF NEW.proficiency_sd IS NOT NULL
             OR NEW.lab_expanded_uncertainty IS NULL OR NEW.provider_expanded_uncertainty IS NULL
             OR NEW.common_coverage_factor IS NULL
             OR NEW.lab_expanded_uncertainty <= 0 OR NEW.provider_expanded_uncertainty <= 0
             OR NEW.common_coverage_factor <= 0
             OR NEW.lab_expanded_uncertainty IN ('NaN'::float8,'Infinity'::float8,'-Infinity'::float8)
             OR NEW.provider_expanded_uncertainty IN ('NaN'::float8,'Infinity'::float8,'-Infinity'::float8)
             OR NEW.common_coverage_factor IN ('NaN'::float8,'Infinity'::float8,'-Infinity'::float8) THEN
            RAISE EXCEPTION 'PT/ILC En-score requires positive finite expanded uncertainties and a common coverage factor';
          END IF;
          combined_uncertainty := sqrt(
            NEW.lab_expanded_uncertainty * NEW.lab_expanded_uncertainty
            + NEW.provider_expanded_uncertainty * NEW.provider_expanded_uncertainty);
          IF combined_uncertainty <= 0
             OR combined_uncertainty IN ('NaN'::float8,'Infinity'::float8,'-Infinity'::float8) THEN
            RAISE EXCEPTION 'PT/ILC combined expanded uncertainty is invalid';
          END IF;
          score_value := (submission_row.result_value - NEW.assigned_value) / combined_uncertainty;
          IF score_value IN ('NaN'::float8,'Infinity'::float8,'-Infinity'::float8) THEN
            RAISE EXCEPTION 'PT/ILC En-score is not finite';
          END IF;
        ELSE
          RAISE EXCEPTION 'Unsupported PT/ILC evaluation method';
        END IF;

        IF abs(score_value - NEW.score) > 0.000000001 THEN
          RAISE EXCEPTION 'PT/ILC score does not match source result and provider evaluation method';
        END IF;
        expected_outcome := CASE WHEN abs(score_value) <= good_band THEN 'satisfactory'
          WHEN abs(score_value) < warning_band THEN 'warning' ELSE 'unsatisfactory' END;
        IF NEW.outcome <> expected_outcome THEN
          RAISE EXCEPTION 'PT/ILC outcome does not match provider evaluation bands';
        END IF;
        SELECT is_active INTO actor_active FROM users WHERE id=NEW.evaluated_by FOR UPDATE;
        IF COALESCE(actor_active,false)=false THEN
          RAISE EXCEPTION 'PT/ILC evaluator must be active';
        END IF;
        RETURN NEW;
      END;
      $function$
    """)


def downgrade() -> None:
    op.execute("""
      DO $function$
      BEGIN
        IF EXISTS (SELECT 1 FROM proficiency_testing_evaluations WHERE evaluation_method='en_score') THEN
          RAISE EXCEPTION 'Cannot downgrade PT/ILC En-score support while En-score evaluations exist';
        END IF;
      END;
      $function$;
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
        IF COALESCE(actor_active,false)=false THEN
          RAISE EXCEPTION 'PT/ILC evaluator must be active';
        END IF;
        RETURN NEW;
      END;
      $function$
    """)
    op.execute("""
      ALTER TABLE proficiency_testing_evaluations
        DROP CONSTRAINT IF EXISTS ck_ptilc_evaluation_parameters,
        DROP CONSTRAINT IF EXISTS ck_ptilc_evaluation_method,
        DROP COLUMN IF EXISTS evaluation_method,
        DROP COLUMN IF EXISTS lab_expanded_uncertainty,
        DROP COLUMN IF EXISTS provider_expanded_uncertainty,
        DROP COLUMN IF EXISTS common_coverage_factor,
        ALTER COLUMN proficiency_sd SET NOT NULL
    """)
