"""Protect method validation protocols and review evidence at database level."""

from alembic import op

revision = "0158_method_validation_database_guard"
down_revision = "0157_electrical_measurement_nonconformity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    CREATE OR REPLACE FUNCTION guard_method_validation_evidence()
    RETURNS trigger AS $$
    BEGIN
        IF TG_OP = 'DELETE' THEN
            RAISE EXCEPTION 'Method validation records are controlled evidence and cannot be deleted';
        END IF;

        IF ROW(
            NEW.validation_code, NEW.method_document_id, NEW.method_version,
            NEW.activity_type, NEW.intended_use, NEW.product_family, NEW.test_stage,
            NEW.characteristics, NEW.acceptance_criteria, NEW.protocol_reference,
            NEW.evidence_references, NEW.created_by, NEW.created_at
        ) IS DISTINCT FROM ROW(
            OLD.validation_code, OLD.method_document_id, OLD.method_version,
            OLD.activity_type, OLD.intended_use, OLD.product_family, OLD.test_stage,
            OLD.characteristics, OLD.acceptance_criteria, OLD.protocol_reference,
            OLD.evidence_references, OLD.created_by, OLD.created_at
        ) THEN
            RAISE EXCEPTION 'Method validation protocol and evidence are immutable';
        END IF;

        IF OLD.status <> 'draft'
           OR NEW.status NOT IN ('approved', 'rejected', 'needs_action')
           OR NEW.conclusion IS NULL OR btrim(NEW.conclusion) = ''
           OR NEW.reviewed_by IS NULL OR NEW.reviewed_at IS NULL
           OR NEW.reviewed_by = NEW.created_by THEN
            RAISE EXCEPTION 'Method validation permits only a one-time independent draft review transition';
        END IF;
        RETURN NEW;
    END;
    $$ LANGUAGE plpgsql;
    """)
    op.execute("""
    CREATE TRIGGER trg_method_validation_evidence_guard
    BEFORE UPDATE OR DELETE ON method_validations
    FOR EACH ROW EXECUTE FUNCTION guard_method_validation_evidence();
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_method_validation_evidence_guard ON method_validations")
    op.execute("DROP FUNCTION IF EXISTS guard_method_validation_evidence()")
