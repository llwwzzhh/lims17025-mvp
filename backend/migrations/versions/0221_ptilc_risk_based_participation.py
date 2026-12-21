"""Add risk-based participation planning fields to PT/ILC rounds."""
from alembic import op

revision = "0221_ptilc_risk_based_participation"
down_revision = "0220_ptilc_provider_reports"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
      ALTER TABLE proficiency_testing_programs
        ADD COLUMN risk_level VARCHAR(16),
        ADD COLUMN participation_rationale TEXT,
        ADD COLUMN participation_frequency_months SMALLINT,
        ADD COLUMN interim_monitoring_plan TEXT,
        ADD COLUMN strategy_review_due_at TIMESTAMPTZ,
        ADD CONSTRAINT ck_ptilc_risk_level
          CHECK (risk_level IS NULL OR risk_level IN ('low','medium','high')),
        ADD CONSTRAINT ck_ptilc_participation_frequency
          CHECK (participation_frequency_months IS NULL OR participation_frequency_months BETWEEN 1 AND 60),
        ADD CONSTRAINT ck_ptilc_participation_rationale
          CHECK (participation_rationale IS NULL OR length(trim(participation_rationale)) >= 20),
        ADD CONSTRAINT ck_ptilc_interim_monitoring_plan
          CHECK (interim_monitoring_plan IS NULL OR length(trim(interim_monitoring_plan)) >= 20),
        ADD CONSTRAINT ck_ptilc_strategy_review_due
          CHECK (strategy_review_due_at IS NULL OR strategy_review_due_at > planned_at)
    """)
    op.execute("""
      CREATE FUNCTION validate_ptilc_program_insert() RETURNS trigger LANGUAGE plpgsql AS $function$
      DECLARE actor_active boolean;
      BEGIN
        IF NEW.risk_level IS NULL OR NEW.risk_level NOT IN ('low','medium','high')
           OR length(trim(COALESCE(NEW.participation_rationale,''))) < 20
           OR NEW.participation_frequency_months IS NULL
           OR NEW.participation_frequency_months NOT BETWEEN 1 AND 60
           OR length(trim(COALESCE(NEW.interim_monitoring_plan,''))) < 20
           OR NEW.strategy_review_due_at IS NULL
           OR NEW.strategy_review_due_at <= NEW.planned_at
           OR NEW.strategy_review_due_at <= now() THEN
          RAISE EXCEPTION 'PT/ILC round requires a complete risk-based participation and interim monitoring plan';
        END IF;
        SELECT is_active INTO actor_active FROM users WHERE id=NEW.created_by FOR UPDATE;
        IF COALESCE(actor_active,false)=false THEN
          RAISE EXCEPTION 'PT/ILC program creator must be active';
        END IF;
        RETURN NEW;
      END;
      $function$
    """)
    op.execute("""
      CREATE TRIGGER trg_ptilc_program_insert_guard
      BEFORE INSERT ON proficiency_testing_programs
      FOR EACH ROW EXECUTE FUNCTION validate_ptilc_program_insert()
    """)


def downgrade() -> None:
    op.execute("""
      DO $function$
      BEGIN
        IF EXISTS (SELECT 1 FROM proficiency_testing_programs WHERE risk_level IS NOT NULL
          OR participation_rationale IS NOT NULL OR participation_frequency_months IS NOT NULL
          OR interim_monitoring_plan IS NOT NULL OR strategy_review_due_at IS NOT NULL)
           OR EXISTS (SELECT 1 FROM proficiency_testing_events WHERE event_type='strategy_reviewed') THEN
          RAISE EXCEPTION 'Cannot downgrade PT/ILC risk planning while risk-based strategy records exist';
        END IF;
      END;
      $function$;
    """)
    op.execute("DROP TRIGGER IF EXISTS trg_ptilc_program_insert_guard ON proficiency_testing_programs")
    op.execute("DROP FUNCTION IF EXISTS validate_ptilc_program_insert()")
    op.execute("""
      ALTER TABLE proficiency_testing_programs
        DROP CONSTRAINT IF EXISTS ck_ptilc_risk_level,
        DROP CONSTRAINT IF EXISTS ck_ptilc_participation_frequency,
        DROP CONSTRAINT IF EXISTS ck_ptilc_participation_rationale,
        DROP CONSTRAINT IF EXISTS ck_ptilc_interim_monitoring_plan,
        DROP CONSTRAINT IF EXISTS ck_ptilc_strategy_review_due,
        DROP COLUMN IF EXISTS risk_level,
        DROP COLUMN IF EXISTS participation_rationale,
        DROP COLUMN IF EXISTS participation_frequency_months,
        DROP COLUMN IF EXISTS interim_monitoring_plan,
        DROP COLUMN IF EXISTS strategy_review_due_at
    """)
