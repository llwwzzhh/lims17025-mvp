"""Enforce controlled reliability observation correction decisions in PostgreSQL."""

from alembic import op

revision = "0187_lab_reliability_correction_database_guard"
down_revision = "0186_lab_reliability_evidence_database_guards"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_lab_reliability_observation_correction()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Reliability correction history cannot be deleted';
            END IF;

            IF (to_jsonb(OLD) - ARRAY[
                'status', 'reviewed_by', 'reviewed_at', 'review_notes',
                'approved_by', 'approved_at', 'approval_notes',
                'impact_assessment_status', 'impact_assessment_decision',
                'impact_assessment_notes', 'impact_assessment_evidence_reference',
                'impact_assessed_by', 'impact_assessed_at', 'nonconformity_id'
            ]) IS DISTINCT FROM (to_jsonb(NEW) - ARRAY[
                'status', 'reviewed_by', 'reviewed_at', 'review_notes',
                'approved_by', 'approved_at', 'approval_notes',
                'impact_assessment_status', 'impact_assessment_decision',
                'impact_assessment_notes', 'impact_assessment_evidence_reference',
                'impact_assessed_by', 'impact_assessed_at', 'nonconformity_id'
            ]) THEN
                RAISE EXCEPTION 'Reliability correction proposal and source identity are immutable';
            END IF;

            IF OLD.status = 'pending_review' AND NEW.status IN ('reviewed', 'rejected') THEN
                IF OLD.reviewed_by IS NOT NULL OR OLD.reviewed_at IS NOT NULL
                   OR NEW.reviewed_by IS NULL OR NEW.reviewed_at IS NULL
                   OR NEW.reviewed_by = NEW.requested_by
                   OR NEW.approved_by IS DISTINCT FROM OLD.approved_by
                   OR NEW.approved_at IS DISTINCT FROM OLD.approved_at
                   OR NEW.approval_notes IS DISTINCT FROM OLD.approval_notes
                   OR NEW.impact_assessment_status IS DISTINCT FROM OLD.impact_assessment_status
                   OR NEW.impact_assessment_decision IS DISTINCT FROM OLD.impact_assessment_decision
                   OR NEW.impact_assessment_notes IS DISTINCT FROM OLD.impact_assessment_notes
                   OR NEW.impact_assessment_evidence_reference IS DISTINCT FROM OLD.impact_assessment_evidence_reference
                   OR NEW.impact_assessed_by IS DISTINCT FROM OLD.impact_assessed_by
                   OR NEW.impact_assessed_at IS DISTINCT FROM OLD.impact_assessed_at
                   OR NEW.nonconformity_id IS DISTINCT FROM OLD.nonconformity_id THEN
                    RAISE EXCEPTION 'Reliability correction review requires an independent reviewer and timestamp only';
                END IF;
                RETURN NEW;
            END IF;

            IF OLD.status = 'reviewed' AND NEW.status = 'approved' THEN
                IF OLD.reviewed_by IS NULL OR OLD.reviewed_at IS NULL
                   OR NEW.reviewed_by IS DISTINCT FROM OLD.reviewed_by
                   OR NEW.reviewed_at IS DISTINCT FROM OLD.reviewed_at
                   OR NEW.approved_by IS NULL
                   OR NEW.approved_by IN (NEW.requested_by, NEW.reviewed_by)
                   OR NEW.approved_at IS NULL
                   OR OLD.approved_by IS NOT NULL OR OLD.approved_at IS NOT NULL
                   OR NEW.review_notes IS DISTINCT FROM OLD.review_notes
                   OR OLD.impact_assessment_status <> 'awaiting_approval'
                   OR OLD.impact_assessment_decision IS NOT NULL
                   OR OLD.impact_assessed_by IS NOT NULL
                   OR OLD.impact_assessed_at IS NOT NULL
                   OR NEW.impact_assessment_status IS DISTINCT FROM
                      (CASE WHEN NEW.field_name = 'notes' THEN 'not_required' ELSE 'pending_assessment' END)
                   OR NEW.impact_assessment_decision IS DISTINCT FROM OLD.impact_assessment_decision
                   OR NEW.impact_assessment_notes IS DISTINCT FROM OLD.impact_assessment_notes
                   OR NEW.impact_assessment_evidence_reference IS DISTINCT FROM OLD.impact_assessment_evidence_reference
                   OR NEW.impact_assessed_by IS DISTINCT FROM OLD.impact_assessed_by
                   OR NEW.impact_assessed_at IS DISTINCT FROM OLD.impact_assessed_at THEN
                    RAISE EXCEPTION 'Reliability correction approval requires an independent approver and correct impact state';
                END IF;
                RETURN NEW;
            END IF;

            IF OLD.status = 'approved' AND NEW.status = 'approved'
               AND OLD.impact_assessment_status = 'pending_assessment'
               AND NEW.impact_assessment_status IN (
                    'assessed_no_additional_nc', 'assessed_existing_nc',
                    'follow_up_required', 'nc_created'
               ) THEN
                IF NEW.status IS DISTINCT FROM OLD.status
                   OR NEW.reviewed_by IS DISTINCT FROM OLD.reviewed_by
                   OR NEW.reviewed_at IS DISTINCT FROM OLD.reviewed_at
                   OR NEW.review_notes IS DISTINCT FROM OLD.review_notes
                   OR NEW.approved_by IS DISTINCT FROM OLD.approved_by
                   OR NEW.approved_at IS DISTINCT FROM OLD.approved_at
                   OR NEW.approval_notes IS DISTINCT FROM OLD.approval_notes
                   OR OLD.impact_assessment_decision IS NOT NULL
                   OR OLD.impact_assessment_notes IS NOT NULL
                   OR OLD.impact_assessment_evidence_reference IS NOT NULL
                   OR OLD.impact_assessed_by IS NOT NULL
                   OR OLD.impact_assessed_at IS NOT NULL
                   OR NEW.impact_assessment_decision NOT IN (
                        'no_additional_nc', 'existing_nc_sufficient',
                        'follow_up_required', 'new_nc_required'
                   )
                   OR NEW.impact_assessment_decision IS NULL
                   OR NEW.impact_assessment_notes IS NULL
                   OR NULLIF(BTRIM(NEW.impact_assessment_evidence_reference), '') IS NULL
                   OR NEW.impact_assessed_by IS NULL
                   OR NEW.impact_assessed_by IN (NEW.requested_by, NEW.reviewed_by, NEW.approved_by)
                   OR NEW.impact_assessed_at IS NULL
                   OR NEW.impact_assessment_status IS DISTINCT FROM (CASE NEW.impact_assessment_decision
                        WHEN 'no_additional_nc' THEN 'assessed_no_additional_nc'
                        WHEN 'existing_nc_sufficient' THEN 'assessed_existing_nc'
                        WHEN 'follow_up_required' THEN 'follow_up_required'
                        WHEN 'new_nc_required' THEN 'nc_created'
                        ELSE NULL
                   END) THEN
                    RAISE EXCEPTION 'Reliability correction impact assessment requires a distinct assessor and complete decision evidence';
                END IF;
                RETURN NEW;
            END IF;

            RAISE EXCEPTION 'Reliability correction lifecycle transition is not permitted';
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_lab_reliability_correction_lifecycle_guard
        BEFORE UPDATE OR DELETE ON laboratory_reliability_observation_corrections
        FOR EACH ROW
        EXECUTE FUNCTION guard_lab_reliability_observation_correction()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_lab_reliability_correction_lifecycle_guard ON laboratory_reliability_observation_corrections")
    op.execute("DROP FUNCTION IF EXISTS guard_lab_reliability_observation_correction()")
