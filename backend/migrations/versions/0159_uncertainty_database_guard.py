"""Protect measurement uncertainty budgets and review history in PostgreSQL."""

from alembic import op

revision = "0159_uncertainty_database_guard"
down_revision = "0158_method_validation_database_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    CREATE OR REPLACE FUNCTION guard_measurement_uncertainty_assessment()
    RETURNS trigger AS $$
    BEGIN
        IF TG_OP = 'DELETE' THEN
            RAISE EXCEPTION 'Measurement uncertainty assessments cannot be deleted; retain the review history';
        END IF;

        IF ROW(
            NEW.assessment_code, NEW.method_validation_id, NEW.measurand,
            NEW.measurement_range, NEW.unit, NEW.budget_components,
            NEW.combined_standard_uncertainty, NEW.coverage_factor,
            NEW.expanded_uncertainty, NEW.effective_degrees_of_freedom,
            NEW.confidence_level, NEW.decision_rule, NEW.created_by, NEW.created_at
        ) IS DISTINCT FROM ROW(
            OLD.assessment_code, OLD.method_validation_id, OLD.measurand,
            OLD.measurement_range, OLD.unit, OLD.budget_components,
            OLD.combined_standard_uncertainty, OLD.coverage_factor,
            OLD.expanded_uncertainty, OLD.effective_degrees_of_freedom,
            OLD.confidence_level, OLD.decision_rule, OLD.created_by, OLD.created_at
        ) THEN
            RAISE EXCEPTION 'Uncertainty budget and identity are immutable; create a new assessment revision instead';
        END IF;

        IF OLD.status <> 'draft'
           OR NEW.status NOT IN ('approved', 'rejected', 'needs_action')
           OR NEW.conclusion IS NULL OR btrim(NEW.conclusion) = ''
           OR NEW.reviewed_by IS NULL OR NEW.reviewed_at IS NULL
           OR NEW.reviewed_by = NEW.created_by THEN
            RAISE EXCEPTION 'Uncertainty assessment permits only a one-time independent draft review transition';
        END IF;
        RETURN NEW;
    END;
    $$ LANGUAGE plpgsql;
    """)
    op.execute("""
    CREATE TRIGGER trg_measurement_uncertainty_assessment_guard
    BEFORE UPDATE OR DELETE ON measurement_uncertainty_assessments
    FOR EACH ROW EXECUTE FUNCTION guard_measurement_uncertainty_assessment();
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_measurement_uncertainty_assessment_guard ON measurement_uncertainty_assessments")
    op.execute("DROP FUNCTION IF EXISTS guard_measurement_uncertainty_assessment()")
