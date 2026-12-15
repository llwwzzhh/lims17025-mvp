"""Create append-only PT/ILC program, submission and evaluation evidence."""
from alembic import op

revision = "0217_proficiency_testing_ilc"
down_revision = "0216_laboratory_external_assessments"
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.execute("""
      CREATE TABLE proficiency_testing_programs (
        id SERIAL PRIMARY KEY, program_code VARCHAR(80) NOT NULL UNIQUE,
        program_type VARCHAR(20) NOT NULL CHECK (program_type IN ('pt','ilc')),
        provider_name VARCHAR(240) NOT NULL, round_reference VARCHAR(160) NOT NULL,
        product_family VARCHAR(160) NOT NULL,
        test_stage VARCHAR(40) NOT NULL CHECK (test_stage IN ('final','reliability','fa','electrical','package','other')),
        measurand VARCHAR(240) NOT NULL, method_reference VARCHAR(240) NOT NULL,
        planned_at TIMESTAMPTZ NOT NULL, due_at TIMESTAMPTZ NOT NULL CHECK (due_at > planned_at),
        evaluation_criteria JSONB NOT NULL CHECK (jsonb_typeof(evaluation_criteria)='object' AND evaluation_criteria <> '{}'::jsonb),
        notes TEXT NOT NULL, status VARCHAR(24) NOT NULL DEFAULT 'planned'
          CHECK (status IN ('planned','in_progress','submitted','evaluated','closed')),
        created_by INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
      )
    """)
    op.execute("""
      CREATE TABLE proficiency_testing_submissions (
        id SERIAL PRIMARY KEY, program_id INTEGER NOT NULL REFERENCES proficiency_testing_programs(id) ON DELETE RESTRICT,
        result_value DOUBLE PRECISION NOT NULL CHECK (result_value > '-Infinity'::float8 AND result_value < 'Infinity'::float8),
        result_unit VARCHAR(80) NOT NULL, submitted_by INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
        submitted_at TIMESTAMPTZ NOT NULL DEFAULT now(), evidence_filename VARCHAR(240) NOT NULL,
        evidence_sha256 VARCHAR(64) NOT NULL CHECK (evidence_sha256 ~ '^[a-fA-F0-9]{64}$'),
        evidence_reference VARCHAR(500) NOT NULL, result_note TEXT NOT NULL,
        CONSTRAINT uq_ptilc_program_submission UNIQUE(program_id)
      )
    """)
    op.execute("""
      CREATE TABLE proficiency_testing_evaluations (
        id SERIAL PRIMARY KEY, program_id INTEGER NOT NULL REFERENCES proficiency_testing_programs(id) ON DELETE RESTRICT,
        submission_id INTEGER NOT NULL UNIQUE REFERENCES proficiency_testing_submissions(id) ON DELETE RESTRICT,
        assigned_value DOUBLE PRECISION NOT NULL CHECK (assigned_value > '-Infinity'::float8 AND assigned_value < 'Infinity'::float8),
        proficiency_sd DOUBLE PRECISION NOT NULL CHECK (proficiency_sd > 0 AND proficiency_sd < 'Infinity'::float8),
        score DOUBLE PRECISION NOT NULL, outcome VARCHAR(24) NOT NULL CHECK(outcome IN ('satisfactory','warning','unsatisfactory')),
        provider_criteria JSONB NOT NULL CHECK(jsonb_typeof(provider_criteria)='object'),
        evaluated_by INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
        reviewed_by INTEGER REFERENCES users(id) ON DELETE RESTRICT, review_notes TEXT,
        evaluated_at TIMESTAMPTZ NOT NULL DEFAULT now()
      )
    """)
    op.execute("""
      CREATE TABLE proficiency_testing_reviews (
        id SERIAL PRIMARY KEY,
        evaluation_id INTEGER NOT NULL UNIQUE REFERENCES proficiency_testing_evaluations(id) ON DELETE RESTRICT,
        reviewed_by INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
        review_notes TEXT NOT NULL CHECK (length(trim(review_notes)) >= 10),
        reviewed_at TIMESTAMPTZ NOT NULL DEFAULT now()
      )
    """)
    op.execute("""
      CREATE TABLE proficiency_testing_events (
        id SERIAL PRIMARY KEY, program_id INTEGER NOT NULL REFERENCES proficiency_testing_programs(id) ON DELETE RESTRICT,
        event_type VARCHAR(40) NOT NULL, actor_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
        notes TEXT NOT NULL, event_data JSONB NOT NULL DEFAULT '{}'::jsonb,
        occurred_at TIMESTAMPTZ NOT NULL DEFAULT now()
      )
    """)
    op.execute("""
      CREATE TABLE proficiency_testing_nc_links (
        id SERIAL PRIMARY KEY, evaluation_id INTEGER NOT NULL UNIQUE REFERENCES proficiency_testing_evaluations(id) ON DELETE RESTRICT,
        nonconformity_id INTEGER NOT NULL REFERENCES nonconformities(id) ON DELETE RESTRICT,
        rationale TEXT NOT NULL, linked_by INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
        linked_at TIMESTAMPTZ NOT NULL DEFAULT now()
      )
    """)
    op.execute("""
      CREATE FUNCTION guard_ptilc_append_only() RETURNS trigger LANGUAGE plpgsql AS $function$
      BEGIN RAISE EXCEPTION 'PT/ILC evidence is append-only'; END;
      $function$
    """)
    for table in ("proficiency_testing_submissions","proficiency_testing_evaluations","proficiency_testing_reviews","proficiency_testing_events","proficiency_testing_nc_links"):
        op.execute(f"CREATE TRIGGER trg_{table}_immutable BEFORE UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION guard_ptilc_append_only()")
    op.execute("""
      CREATE FUNCTION guard_ptilc_program_mutation() RETURNS trigger LANGUAGE plpgsql AS $function$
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
        IF NOT transition_allowed THEN
          RAISE EXCEPTION 'Invalid PT/ILC program status transition';
        END IF;
        RETURN NEW;
      END;
      $function$
    """)
    op.execute("CREATE TRIGGER trg_ptilc_program_guard BEFORE UPDATE OR DELETE ON proficiency_testing_programs FOR EACH ROW EXECUTE FUNCTION guard_ptilc_program_mutation()")

def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_ptilc_program_guard ON proficiency_testing_programs")
    op.execute("DROP FUNCTION IF EXISTS guard_ptilc_program_mutation()")
    for table in ("proficiency_testing_submissions","proficiency_testing_evaluations","proficiency_testing_events","proficiency_testing_nc_links"):
        op.execute(f"DROP TRIGGER IF EXISTS trg_{table}_immutable ON {table}")
    op.execute("DROP FUNCTION IF EXISTS guard_ptilc_append_only()")
    for table in ("proficiency_testing_nc_links","proficiency_testing_events","proficiency_testing_reviews","proficiency_testing_evaluations","proficiency_testing_submissions","proficiency_testing_programs"):
        op.execute(f"DROP TABLE IF EXISTS {table}")
