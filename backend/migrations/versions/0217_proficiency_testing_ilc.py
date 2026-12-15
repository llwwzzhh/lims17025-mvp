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
      CREATE FUNCTION validate_ptilc_submission_insert() RETURNS trigger LANGUAGE plpgsql AS $function$
      DECLARE program_row record;
      DECLARE actor_active boolean;
      BEGIN
        SELECT status, due_at INTO program_row FROM proficiency_testing_programs
          WHERE id=NEW.program_id FOR UPDATE;
        IF NOT FOUND OR program_row.status NOT IN ('planned','in_progress') OR program_row.due_at < now() THEN
          RAISE EXCEPTION 'PT/ILC result submission is not permitted for this program or after its deadline';
        END IF;
        IF NEW.evidence_sha256 !~ '^[a-fA-F0-9]{64} RETURNS trigger LANGUAGE plpgsql AS $function$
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
    for table in ("proficiency_testing_submissions","proficiency_testing_evaluations","proficiency_testing_reviews","proficiency_testing_events","proficiency_testing_nc_links"):
        op.execute(f"DROP TRIGGER IF EXISTS trg_{table}_immutable ON {table}")
    for trigger, table, function in (
        ("trg_ptilc_submission_insert_guard", "proficiency_testing_submissions", "validate_ptilc_submission_insert"),
        ("trg_ptilc_evaluation_insert_guard", "proficiency_testing_evaluations", "validate_ptilc_evaluation_insert"),
        ("trg_ptilc_review_insert_guard", "proficiency_testing_reviews", "validate_ptilc_review_insert"),
        ("trg_ptilc_nc_link_insert_guard", "proficiency_testing_nc_links", "validate_ptilc_nc_link_insert"),
        ("trg_ptilc_event_insert_guard", "proficiency_testing_events", "validate_ptilc_event_insert"),
    ):
        op.execute(f"DROP TRIGGER IF EXISTS {trigger} ON {table}")
        op.execute(f"DROP FUNCTION IF EXISTS {function}()")
    op.execute("DROP FUNCTION IF EXISTS guard_ptilc_append_only()")
    for table in ("proficiency_testing_nc_links","proficiency_testing_events","proficiency_testing_reviews","proficiency_testing_evaluations","proficiency_testing_submissions","proficiency_testing_programs"):
        op.execute(f"DROP TABLE IF EXISTS {table}")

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
    op.execute("CREATE TRIGGER trg_ptilc_submission_insert_guard BEFORE INSERT ON proficiency_testing_submissions FOR EACH ROW EXECUTE FUNCTION validate_ptilc_submission_insert()")
    op.execute("""
      CREATE FUNCTION validate_ptilc_evaluation_insert() RETURNS trigger LANGUAGE plpgsql AS $function$
      DECLARE submission_row record;
      DECLARE program_criteria jsonb;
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
        IF good_band <= 0 OR warning_band <= good_band OR warning_band='Infinity'::float8 THEN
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
    op.execute("CREATE TRIGGER trg_ptilc_evaluation_insert_guard BEFORE INSERT ON proficiency_testing_evaluations FOR EACH ROW EXECUTE FUNCTION validate_ptilc_evaluation_insert()")
    op.execute("""
      CREATE FUNCTION validate_ptilc_review_insert() RETURNS trigger LANGUAGE plpgsql AS $function$
      DECLARE evaluator_id integer;
      DECLARE actor_active boolean;
      BEGIN
        SELECT evaluated_by INTO evaluator_id FROM proficiency_testing_evaluations
          WHERE id=NEW.evaluation_id FOR UPDATE;
        IF NOT FOUND OR evaluator_id=NEW.reviewed_by OR length(trim(NEW.review_notes)) < 10 THEN
          RAISE EXCEPTION 'PT/ILC review requires an existing evaluation, independent reviewer and substantive notes';
        END IF;
        SELECT is_active INTO actor_active FROM users WHERE id=NEW.reviewed_by FOR UPDATE;
        IF COALESCE(actor_active,false)=false THEN RAISE EXCEPTION 'PT/ILC reviewer must be active'; END IF;
        RETURN NEW;
      END;
      $function$
    """)
    op.execute("CREATE TRIGGER trg_ptilc_review_insert_guard BEFORE INSERT ON proficiency_testing_reviews FOR EACH ROW EXECUTE FUNCTION validate_ptilc_review_insert()")
    op.execute("""
      CREATE FUNCTION validate_ptilc_nc_link_insert() RETURNS trigger LANGUAGE plpgsql AS $function$
      DECLARE outcome_value varchar(24);
      DECLARE actor_active boolean;
      BEGIN
        SELECT outcome INTO outcome_value FROM proficiency_testing_evaluations
          WHERE id=NEW.evaluation_id FOR UPDATE;
        IF NOT FOUND OR outcome_value <> 'unsatisfactory'
           OR NOT EXISTS (SELECT 1 FROM proficiency_testing_reviews WHERE evaluation_id=NEW.evaluation_id)
           OR length(trim(NEW.rationale)) < 20 THEN
          RAISE EXCEPTION 'Only independently reviewed unsatisfactory PT/ILC outcomes may link to a formal NC';
        END IF;
        SELECT is_active INTO actor_active FROM users WHERE id=NEW.linked_by FOR UPDATE;
        IF COALESCE(actor_active,false)=false THEN RAISE EXCEPTION 'PT/ILC NC linker must be active'; END IF;
        RETURN NEW;
      END;
      $function$
    """)
    op.execute("CREATE TRIGGER trg_ptilc_nc_link_insert_guard BEFORE INSERT ON proficiency_testing_nc_links FOR EACH ROW EXECUTE FUNCTION validate_ptilc_nc_link_insert()")
    op.execute("""
      CREATE FUNCTION validate_ptilc_event_insert() RETURNS trigger LANGUAGE plpgsql AS $function$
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
    op.execute("CREATE TRIGGER trg_ptilc_event_insert_guard BEFORE INSERT ON proficiency_testing_events FOR EACH ROW EXECUTE FUNCTION validate_ptilc_event_insert()")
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
    for table in ("proficiency_testing_submissions","proficiency_testing_evaluations","proficiency_testing_reviews","proficiency_testing_events","proficiency_testing_nc_links"):
        op.execute(f"DROP TRIGGER IF EXISTS trg_{table}_immutable ON {table}")
    op.execute("DROP FUNCTION IF EXISTS guard_ptilc_append_only()")
    for table in ("proficiency_testing_nc_links","proficiency_testing_events","proficiency_testing_reviews","proficiency_testing_evaluations","proficiency_testing_submissions","proficiency_testing_programs"):
        op.execute(f"DROP TABLE IF EXISTS {table}")
