"""Enforce personnel competence and authorization eligibility at the database boundary."""

from alembic import op

revision = "0214_personnel_competence_insert_guard"
down_revision = "0213_document_read_acknowledgement_provenance"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION validate_personnel_competence_insert()
        RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE
            subject_active boolean;
            assessor_active boolean;
        BEGIN
            IF NEW.user_id IS NULL OR NEW.user_id <= 0
               OR NEW.assessor_id IS NULL OR NEW.assessor_id <= 0
               OR NEW.user_id = NEW.assessor_id THEN
                RAISE EXCEPTION 'Competence assessment requires a distinct positive user and assessor';
            END IF;
            IF NEW.test_type IS NULL OR length(trim(NEW.test_type)) = 0
               OR NEW.method_code IS NULL OR length(trim(NEW.method_code)) = 0
               OR NEW.assessment_notes IS NULL OR length(trim(NEW.assessment_notes)) < 20
               OR NEW.evidence_reference IS NULL OR length(trim(NEW.evidence_reference)) < 3 THEN
                RAISE EXCEPTION 'Competence assessment requires method, substantive notes and traceable evidence';
            END IF;
            IF NEW.assessment_type NOT IN ('training', 'practical', 'witness', 'proficiency', 'periodic_review')
               OR NEW.outcome NOT IN ('competent', 'not_yet_competent', 'restricted') THEN
                RAISE EXCEPTION 'Invalid competence assessment type or outcome';
            END IF;
            IF NEW.assessed_at IS NULL OR NEW.created_at IS NULL
               OR NEW.assessed_at > now() OR NEW.created_at > now()
               OR (NEW.review_due_at IS NOT NULL AND NEW.review_due_at <= NEW.assessed_at) THEN
                RAISE EXCEPTION 'Competence assessment timestamps are invalid';
            END IF;

            SELECT is_active INTO subject_active
            FROM users WHERE id = NEW.user_id FOR UPDATE;
            SELECT is_active INTO assessor_active
            FROM users WHERE id = NEW.assessor_id FOR UPDATE;
            IF COALESCE(subject_active, false) = false
               OR COALESCE(assessor_active, false) = false THEN
                RAISE EXCEPTION 'Competence assessment requires active subject and independent assessor';
            END IF;
            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_personnel_competence_insert_guard
        BEFORE INSERT ON personnel_competence_assessments
        FOR EACH ROW EXECUTE FUNCTION validate_personnel_competence_insert();
    """)
    op.execute("""
        CREATE OR REPLACE FUNCTION validate_personnel_authorization_insert()
        RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE
            subject_active boolean;
            issuer_active boolean;
            latest_assessment record;
            overlapping_id integer;
        BEGIN
            IF NEW.user_id IS NULL OR NEW.user_id <= 0
               OR NEW.authorized_by IS NULL OR NEW.authorized_by <= 0
               OR NEW.user_id = NEW.authorized_by THEN
                RAISE EXCEPTION 'Authorization requires a distinct positive user and issuer';
            END IF;
            IF NEW.test_type IS NULL OR length(trim(NEW.test_type)) = 0
               OR NEW.method_code IS NULL OR length(trim(NEW.method_code)) = 0
               OR NEW.scope_description IS NULL OR length(trim(NEW.scope_description)) = 0
               OR NEW.status <> 'active' OR NEW.valid_from IS NULL
               OR (NEW.valid_until IS NOT NULL AND NEW.valid_until <= NEW.valid_from) THEN
                RAISE EXCEPTION 'New personnel authorization has invalid scope, status or validity';
            END IF;

            SELECT is_active INTO subject_active
            FROM users WHERE id = NEW.user_id FOR UPDATE;
            SELECT is_active INTO issuer_active
            FROM users WHERE id = NEW.authorized_by FOR UPDATE;
            IF COALESCE(subject_active, false) = false
               OR COALESCE(issuer_active, false) = false THEN
                RAISE EXCEPTION 'Personnel authorization requires active subject and issuer';
            END IF;

            SELECT outcome, assessed_at, review_due_at
            INTO latest_assessment
            FROM personnel_competence_assessments
            WHERE user_id = NEW.user_id
              AND test_type = NEW.test_type
              AND method_code = NEW.method_code
            ORDER BY assessed_at DESC, id DESC
            LIMIT 1;
            IF NOT FOUND OR latest_assessment.outcome <> 'competent'
               OR latest_assessment.assessed_at > now()
               OR latest_assessment.assessed_at > NEW.valid_from
               OR (latest_assessment.review_due_at IS NOT NULL
                   AND latest_assessment.review_due_at <= NEW.valid_from) THEN
                RAISE EXCEPTION 'Personnel authorization requires a current competent method assessment';
            END IF;

            SELECT id INTO overlapping_id
            FROM personnel_authorizations
            WHERE user_id = NEW.user_id
              AND test_type = NEW.test_type
              AND method_code = NEW.method_code
              AND status = 'active'
              AND (valid_until IS NULL OR valid_until > NEW.valid_from)
              AND (NEW.valid_until IS NULL OR valid_from < NEW.valid_until)
            LIMIT 1;
            IF overlapping_id IS NOT NULL THEN
                RAISE EXCEPTION 'Personnel authorization period overlaps an existing active authorization';
            END IF;
            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_personnel_authorization_insert_guard
        BEFORE INSERT ON personnel_authorizations
        FOR EACH ROW EXECUTE FUNCTION validate_personnel_authorization_insert();
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_personnel_authorization_insert_guard ON personnel_authorizations")
    op.execute("DROP FUNCTION IF EXISTS validate_personnel_authorization_insert()")
    op.execute("DROP TRIGGER IF EXISTS trg_personnel_competence_insert_guard ON personnel_competence_assessments")
    op.execute("DROP FUNCTION IF EXISTS validate_personnel_competence_insert()")
