"""Enforce IC failure-analysis case identity and closure lifecycle in PostgreSQL."""

from alembic import op

revision = "0177_ic_failure_analysis_case_database_guard"
down_revision = "0176_ic_semiconductor_evidence_database_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_ic_failure_analysis_case_lifecycle()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'IC failure-analysis case history cannot be deleted';
            END IF;

            IF ROW(
                NEW.case_number, NEW.product_id, NEW.lot_id, NEW.unit_identifier,
                NEW.source_test_run_id, NEW.failure_symptom, NEW.created_by, NEW.created_at
            ) IS DISTINCT FROM ROW(
                OLD.case_number, OLD.product_id, OLD.lot_id, OLD.unit_identifier,
                OLD.source_test_run_id, OLD.failure_symptom, OLD.created_by, OLD.created_at
            ) THEN
                RAISE EXCEPTION 'IC failure-analysis case identity and source scope are immutable';
            END IF;

            IF OLD.status = 'open' AND NEW.status = 'open' THEN
                IF OLD.closed_at IS NOT NULL OR NEW.closed_at IS NOT NULL THEN
                    RAISE EXCEPTION 'FA case closure time can only be recorded during closure';
                END IF;
                RETURN NEW;
            END IF;

            IF OLD.status = 'open' AND NEW.status = 'closed' THEN
                IF (to_jsonb(OLD) - ARRAY['status', 'closed_at'])
                   IS DISTINCT FROM (to_jsonb(NEW) - ARRAY['status', 'closed_at']) THEN
                    RAISE EXCEPTION 'FA case investigation data must be finalized before the closure transition';
                END IF;
                IF NEW.closed_at IS NULL
                   OR NULLIF(BTRIM(NEW.failure_mode), '') IS NULL
                   OR NULLIF(BTRIM(NEW.analysis_method), '') IS NULL
                   OR NULLIF(BTRIM(NEW.root_cause), '') IS NULL
                   OR NULLIF(BTRIM(NEW.corrective_action), '') IS NULL
                   OR NULLIF(BTRIM(NEW.effectiveness_verification), '') IS NULL THEN
                    RAISE EXCEPTION 'FA case closure requires complete failure analysis, corrective action and effectiveness evidence';
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM ic_failure_analysis_evidence WHERE case_id = NEW.id
                ) AND NOT EXISTS (
                    SELECT 1 FROM ic_failure_analysis_attachments WHERE case_id = NEW.id
                ) THEN
                    RAISE EXCEPTION 'FA case closure requires at least one linked evidence record or attachment';
                END IF;
                RETURN NEW;
            END IF;

            RAISE EXCEPTION 'IC failure-analysis cases permit only open -> closed and are immutable after closure';
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_ic_failure_analysis_case_lifecycle_guard
        BEFORE UPDATE OR DELETE ON ic_failure_analysis_cases
        FOR EACH ROW
        EXECUTE FUNCTION guard_ic_failure_analysis_case_lifecycle()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_ic_failure_analysis_case_lifecycle_guard ON ic_failure_analysis_cases")
    op.execute("DROP FUNCTION IF EXISTS guard_ic_failure_analysis_case_lifecycle()")
