"""Guard method change impact review lifecycle and immutable event history."""

from alembic import op

revision = "0165_method_change_impact_database_guard"
down_revision = "0164_document_read_assignment_database_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    CREATE OR REPLACE FUNCTION guard_method_change_impact_assessment()
    RETURNS trigger AS $$
    BEGIN
        IF TG_OP = 'DELETE' THEN
            RAISE EXCEPTION 'Method change impact assessments are controlled evidence and cannot be deleted';
        END IF;

        IF ROW(
            NEW.change_code, NEW.method_document_id, NEW.from_version, NEW.to_version,
            NEW.change_summary, NEW.technical_change_details, NEW.impact_evaluation,
            NEW.evidence_references, NEW.affected_template_ids, NEW.affected_task_ids,
            NEW.affected_report_ids, NEW.created_by, NEW.created_at
        ) IS DISTINCT FROM ROW(
            OLD.change_code, OLD.method_document_id, OLD.from_version, OLD.to_version,
            OLD.change_summary, OLD.technical_change_details, OLD.impact_evaluation,
            OLD.evidence_references, OLD.affected_template_ids, OLD.affected_task_ids,
            OLD.affected_report_ids, OLD.created_by, OLD.created_at
        ) THEN
            RAISE EXCEPTION 'Method change impact scope, evidence and affected-record snapshot are immutable';
        END IF;

        IF OLD.status <> 'pending'
           OR NEW.status NOT IN ('approved', 'rejected')
           OR NEW.proposed_disposition NOT IN ('no_impact', 'revalidation_required', 'retest_required', 'withdraw_method')
           OR NEW.review_conclusion IS NULL OR btrim(NEW.review_conclusion) = ''
           OR NEW.reviewed_by IS NULL OR NEW.reviewed_at IS NULL
           OR NEW.reviewed_by = NEW.created_by THEN
            RAISE EXCEPTION 'Method change impact permits only a complete one-time independent pending review transition';
        END IF;
        RETURN NEW;
    END;
    $$ LANGUAGE plpgsql;
    """)
    op.execute("""
    CREATE TRIGGER trg_method_change_impact_assessment_guard
    BEFORE UPDATE OR DELETE ON method_change_impact_assessments
    FOR EACH ROW EXECUTE FUNCTION guard_method_change_impact_assessment();
    """)
    op.execute("""
    CREATE OR REPLACE FUNCTION reject_method_change_impact_event_mutation()
    RETURNS trigger AS $$
    BEGIN
        RAISE EXCEPTION 'Method change impact events are append-only and cannot be updated or deleted';
    END;
    $$ LANGUAGE plpgsql;
    """)
    op.execute("""
    CREATE TRIGGER trg_method_change_impact_event_append_only
    BEFORE UPDATE OR DELETE ON method_change_impact_events
    FOR EACH ROW EXECUTE FUNCTION reject_method_change_impact_event_mutation();
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_method_change_impact_event_append_only ON method_change_impact_events")
    op.execute("DROP FUNCTION IF EXISTS reject_method_change_impact_event_mutation()")
    op.execute("DROP TRIGGER IF EXISTS trg_method_change_impact_assessment_guard ON method_change_impact_assessments")
    op.execute("DROP FUNCTION IF EXISTS guard_method_change_impact_assessment()")
