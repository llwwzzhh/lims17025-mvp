"""Enforce append-only competence evidence and one-way personnel authorization."""

from alembic import op

revision = "0160_personnel_evidence_database_guard"
down_revision = "0159_uncertainty_database_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    CREATE OR REPLACE FUNCTION reject_personnel_competence_mutation()
    RETURNS trigger AS $$
    BEGIN
        RAISE EXCEPTION 'Personnel competence assessments are append-only and cannot be updated or deleted';
    END;
    $$ LANGUAGE plpgsql;
    """)
    op.execute("""
    CREATE TRIGGER trg_personnel_competence_append_only
    BEFORE UPDATE OR DELETE ON personnel_competence_assessments
    FOR EACH ROW EXECUTE FUNCTION reject_personnel_competence_mutation();
    """)
    op.execute("""
    CREATE OR REPLACE FUNCTION guard_personnel_authorization_mutation()
    RETURNS trigger AS $$
    BEGIN
        IF TG_OP = 'DELETE' THEN
            RAISE EXCEPTION 'Personnel authorizations are retained as historical evidence and cannot be deleted';
        END IF;

        IF ROW(
            NEW.user_id, NEW.test_type, NEW.method_code, NEW.scope_description,
            NEW.valid_from, NEW.valid_until, NEW.authorized_by,
            NEW.evidence_reference, NEW.created_at
        ) IS DISTINCT FROM ROW(
            OLD.user_id, OLD.test_type, OLD.method_code, OLD.scope_description,
            OLD.valid_from, OLD.valid_until, OLD.authorized_by,
            OLD.evidence_reference, OLD.created_at
        ) THEN
            RAISE EXCEPTION 'Personnel authorization identity and scope are immutable';
        END IF;

        IF OLD.status <> 'active' OR NEW.status <> 'revoked' THEN
            RAISE EXCEPTION 'Personnel authorization only permits active-to-revoked transitions';
        END IF;
        RETURN NEW;
    END;
    $$ LANGUAGE plpgsql;
    """)
    op.execute("""
    CREATE TRIGGER trg_personnel_authorization_guard
    BEFORE UPDATE OR DELETE ON personnel_authorizations
    FOR EACH ROW EXECUTE FUNCTION guard_personnel_authorization_mutation();
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_personnel_authorization_guard ON personnel_authorizations")
    op.execute("DROP FUNCTION IF EXISTS guard_personnel_authorization_mutation()")
    op.execute("DROP TRIGGER IF EXISTS trg_personnel_competence_append_only ON personnel_competence_assessments")
    op.execute("DROP FUNCTION IF EXISTS reject_personnel_competence_mutation()")
