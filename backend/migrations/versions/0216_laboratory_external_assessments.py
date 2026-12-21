"""Add immutable external accreditation and assessment records."""

from alembic import op

revision = "0216_laboratory_external_assessments"
down_revision = "0215_quality_objective_nonconformity_link"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE laboratory_external_assessments (
            id SERIAL PRIMARY KEY,
            assessment_code VARCHAR(80) NOT NULL UNIQUE,
            assessment_type VARCHAR(40) NOT NULL CHECK (
                assessment_type IN ('accreditation', 'regulatory', 'customer', 'other')
            ),
            assessing_organization VARCHAR(240) NOT NULL,
            assessment_reference VARCHAR(160),
            assessment_date TIMESTAMPTZ NOT NULL,
            scope TEXT NOT NULL,
            criteria TEXT NOT NULL,
            outcome VARCHAR(30) NOT NULL CHECK (
                outcome IN ('satisfactory', 'findings_raised', 'major_findings', 'suspended')
            ),
            summary TEXT NOT NULL,
            findings JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(findings) = 'array'),
            created_by INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute("CREATE INDEX ix_external_assessment_date ON laboratory_external_assessments(assessment_date)")
    op.execute("CREATE INDEX ix_external_assessment_type ON laboratory_external_assessments(assessment_type)")
    op.execute("""
        CREATE TABLE laboratory_external_assessment_events (
            id SERIAL PRIMARY KEY,
            assessment_id INTEGER NOT NULL REFERENCES laboratory_external_assessments(id) ON DELETE RESTRICT,
            event_type VARCHAR(30) NOT NULL CHECK (event_type IN ('recorded', 'finding_linked')),
            actor_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            notes TEXT NOT NULL,
            event_data JSONB NOT NULL DEFAULT '{}'::jsonb,
            occurred_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute("CREATE INDEX ix_external_assessment_event_assessment ON laboratory_external_assessment_events(assessment_id, occurred_at, id)")
    op.execute("""
        CREATE FUNCTION validate_external_assessment_event_insert()
        RETURNS trigger LANGUAGE plpgsql AS $function$
        DECLARE actor_active boolean;
        BEGIN
            IF NEW.assessment_id IS NULL OR NEW.assessment_id <= 0
               OR NEW.actor_user_id IS NULL OR NEW.actor_user_id <= 0 THEN
                RAISE EXCEPTION 'External assessment event requires positive identifiers';
            END IF;
            IF NEW.event_type NOT IN ('recorded', 'finding_linked')
               OR NEW.notes IS NULL OR length(trim(NEW.notes)) < 5 THEN
                RAISE EXCEPTION 'External assessment event type or notes are invalid';
            END IF;
            IF NEW.occurred_at IS NULL OR NEW.occurred_at > now()
               OR jsonb_typeof(NEW.event_data) <> 'object' THEN
                RAISE EXCEPTION 'External assessment event timestamp or data is invalid';
            END IF;
            SELECT is_active INTO actor_active FROM users WHERE id = NEW.actor_user_id FOR UPDATE;
            IF COALESCE(actor_active, false) = false THEN
                RAISE EXCEPTION 'External assessment event requires an active actor';
            END IF;
            RETURN NEW;
        END;
        $function$
    """)
    op.execute("""
        CREATE TRIGGER trg_external_assessment_event_insert_guard
        BEFORE INSERT ON laboratory_external_assessment_events
        FOR EACH ROW EXECUTE FUNCTION validate_external_assessment_event_insert()
    """)
    op.execute("""
        CREATE TABLE laboratory_external_assessment_finding_links (
            id SERIAL PRIMARY KEY,
            assessment_id INTEGER NOT NULL REFERENCES laboratory_external_assessments(id) ON DELETE RESTRICT,
            finding_code VARCHAR(80) NOT NULL,
            nonconformity_id INTEGER NOT NULL REFERENCES nonconformities(id) ON DELETE RESTRICT,
            rationale TEXT NOT NULL,
            linked_by INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            linked_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_external_assessment_finding_code UNIQUE (assessment_id, finding_code)
        )
    """)
    op.execute("CREATE INDEX ix_external_assessment_finding_link_assessment ON laboratory_external_assessment_finding_links(assessment_id)")
    op.execute("CREATE INDEX ix_external_assessment_finding_link_nc ON laboratory_external_assessment_finding_links(nonconformity_id)")
    op.execute("""
        CREATE FUNCTION validate_external_assessment_finding_link()
        RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE findings_json jsonb;
        DECLARE actor_active boolean;
        DECLARE finding jsonb;
        BEGIN
            IF NEW.assessment_id IS NULL OR NEW.assessment_id <= 0
               OR NEW.nonconformity_id IS NULL OR NEW.nonconformity_id <= 0
               OR NEW.linked_by IS NULL OR NEW.linked_by <= 0 THEN
                RAISE EXCEPTION 'External assessment finding link requires positive identifiers';
            END IF;
            IF NEW.finding_code IS NULL OR length(trim(NEW.finding_code)) = 0
               OR NEW.rationale IS NULL OR length(trim(NEW.rationale)) < 20 THEN
                RAISE EXCEPTION 'External assessment finding link requires code and substantive rationale';
            END IF;
            IF NEW.linked_at IS NULL OR NEW.linked_at > now() THEN
                RAISE EXCEPTION 'External assessment finding link timestamp is invalid';
            END IF;
            SELECT findings INTO findings_json
            FROM laboratory_external_assessments
            WHERE id = NEW.assessment_id FOR UPDATE;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'External assessment does not exist';
            END IF;
            SELECT finding_item.value INTO finding
            FROM jsonb_array_elements(findings_json) AS finding_item(value)
            WHERE finding_item.value->>'finding_code' = NEW.finding_code
              AND finding_item.value->>'classification' IN ('minor_nc', 'major_nc')
            LIMIT 1;
            IF finding IS NULL THEN
                RAISE EXCEPTION 'Only classified nonconformity findings may link to a formal NC';
            END IF;
            SELECT is_active INTO actor_active FROM users WHERE id = NEW.linked_by FOR UPDATE;
            IF COALESCE(actor_active, false) = false THEN
                RAISE EXCEPTION 'External assessment finding link requires an active user';
            END IF;
            RETURN NEW;
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER trg_external_assessment_finding_link_insert_guard
        BEFORE INSERT ON laboratory_external_assessment_finding_links
        FOR EACH ROW EXECUTE FUNCTION validate_external_assessment_finding_link()
    """)
    op.execute("""
        CREATE FUNCTION prevent_external_assessment_evidence_mutation()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'External assessment evidence and links are append-only';
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER trg_external_assessment_immutable
        BEFORE UPDATE OR DELETE ON laboratory_external_assessments
        FOR EACH ROW EXECUTE FUNCTION prevent_external_assessment_evidence_mutation()
    """)
    op.execute("""
        CREATE TRIGGER trg_external_assessment_event_immutable
        BEFORE UPDATE OR DELETE ON laboratory_external_assessment_events
        FOR EACH ROW EXECUTE FUNCTION prevent_external_assessment_evidence_mutation()
    """)
    op.execute("""
        CREATE TRIGGER trg_external_assessment_finding_link_immutable
        BEFORE UPDATE OR DELETE ON laboratory_external_assessment_finding_links
        FOR EACH ROW EXECUTE FUNCTION prevent_external_assessment_evidence_mutation()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_external_assessment_finding_link_immutable ON laboratory_external_assessment_finding_links")
    op.execute("DROP TRIGGER IF EXISTS trg_external_assessment_event_immutable ON laboratory_external_assessment_events")
    op.execute("DROP TRIGGER IF EXISTS trg_external_assessment_event_insert_guard ON laboratory_external_assessment_events")
    op.execute("DROP FUNCTION IF EXISTS validate_external_assessment_event_insert()")
    op.execute("DROP TRIGGER IF EXISTS trg_external_assessment_immutable ON laboratory_external_assessments")
    op.execute("DROP TRIGGER IF EXISTS trg_external_assessment_finding_link_insert_guard ON laboratory_external_assessment_finding_links")
    op.execute("DROP FUNCTION IF EXISTS prevent_external_assessment_evidence_mutation()")
    op.execute("DROP FUNCTION IF EXISTS validate_external_assessment_finding_link()")
    op.execute("DROP TABLE IF EXISTS laboratory_external_assessment_finding_links")
    op.execute("DROP TABLE IF EXISTS laboratory_external_assessment_events")
    op.execute("DROP TABLE IF EXISTS laboratory_external_assessments")
