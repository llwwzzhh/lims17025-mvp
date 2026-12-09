"""Protect calibration impact decisions, report actions and customer notice evidence."""

from alembic import op

revision = "0169_calibration_impact_database_guards"
down_revision = "0168_sample_workflow_database_guards"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_equipment_calibration_impact_assessment()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Calibration impact assessments are controlled evidence and cannot be deleted';
            END IF;
            IF (to_jsonb(NEW) - ARRAY['status', 'disposition', 'review_notes', 'reviewed_by', 'reviewed_at'])
               IS DISTINCT FROM
               (to_jsonb(OLD) - ARRAY['status', 'disposition', 'review_notes', 'reviewed_by', 'reviewed_at']) THEN
                RAISE EXCEPTION 'Calibration impact assessment scope and evidence snapshot are immutable';
            END IF;
            IF OLD.status <> 'pending'
               OR NEW.status <> 'reviewed'
               OR NEW.disposition NOT IN ('no_impact', 'retest_required', 'report_restriction', 'report_revision', 'report_withdrawal')
               OR NEW.review_notes IS NULL OR btrim(NEW.review_notes) = ''
               OR NEW.reviewed_by IS NULL OR NEW.reviewed_at IS NULL
               OR NEW.reviewed_by = NEW.created_by THEN
                RAISE EXCEPTION 'Calibration impact assessment permits only one complete independent review';
            END IF;
            RETURN NEW;
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER trg_equipment_calibration_impact_assessment_guard
        BEFORE UPDATE OR DELETE ON equipment_calibration_impact_assessments
        FOR EACH ROW
        EXECUTE FUNCTION guard_equipment_calibration_impact_assessment()
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_equipment_calibration_impact_report_action()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Calibration impact report actions are controlled evidence and cannot be deleted';
            END IF;
            IF (to_jsonb(NEW) - ARRAY['status', 'evidence_reference', 'replacement_report_id', 'completed_by', 'completed_at'])
               IS DISTINCT FROM
               (to_jsonb(OLD) - ARRAY['status', 'evidence_reference', 'replacement_report_id', 'completed_by', 'completed_at']) THEN
                RAISE EXCEPTION 'Calibration impact report action identity and rationale are immutable';
            END IF;
            IF OLD.status <> 'planned' OR NEW.status <> 'completed'
               OR NEW.evidence_reference IS NULL OR btrim(NEW.evidence_reference) = ''
               OR NEW.completed_by IS NULL OR NEW.completed_at IS NULL THEN
                RAISE EXCEPTION 'Calibration impact report action permits only one complete evidence-backed completion';
            END IF;
            RETURN NEW;
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER trg_equipment_calibration_impact_report_action_guard
        BEFORE UPDATE OR DELETE ON equipment_calibration_impact_report_actions
        FOR EACH ROW
        EXECUTE FUNCTION guard_equipment_calibration_impact_report_action()
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_equipment_calibration_report_restriction()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Calibration report restrictions are controlled history and cannot be deleted';
            END IF;
            IF OLD.status = 'pending' AND NEW.status = 'active' THEN
                IF (to_jsonb(NEW) - ARRAY['status', 'approved_by', 'approved_at', 'approval_notes'])
                   IS DISTINCT FROM
                   (to_jsonb(OLD) - ARRAY['status', 'approved_by', 'approved_at', 'approval_notes'])
                   OR NEW.approved_by IS NULL OR NEW.approved_at IS NULL
                   OR NEW.approval_notes IS NULL OR btrim(NEW.approval_notes) = ''
                   OR NEW.approved_by = NEW.created_by THEN
                    RAISE EXCEPTION 'Calibration report restriction approval must be complete and independent';
                END IF;
                RETURN NEW;
            ELSIF OLD.status = 'active' AND NEW.status = 'released' THEN
                IF (to_jsonb(NEW) - ARRAY['status', 'released_by', 'released_at', 'release_reason', 'release_evidence'])
                   IS DISTINCT FROM
                   (to_jsonb(OLD) - ARRAY['status', 'released_by', 'released_at', 'release_reason', 'release_evidence'])
                   OR NEW.released_by IS NULL OR NEW.released_at IS NULL
                   OR NEW.release_reason IS NULL OR btrim(NEW.release_reason) = ''
                   OR NEW.release_evidence IS NULL OR btrim(NEW.release_evidence) = '' THEN
                    RAISE EXCEPTION 'Calibration report restriction release requires complete reason and evidence';
                END IF;
                RETURN NEW;
            END IF;
            RAISE EXCEPTION 'Calibration report restriction has an invalid lifecycle transition';
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER trg_equipment_calibration_report_restriction_guard
        BEFORE UPDATE OR DELETE ON equipment_calibration_report_restrictions
        FOR EACH ROW
        EXECUTE FUNCTION guard_equipment_calibration_report_restriction()
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_equipment_calibration_restriction_notice()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Calibration restriction notices are controlled evidence and cannot be deleted';
            END IF;
            IF (to_jsonb(NEW) - ARRAY[
                'acknowledged_at', 'acknowledged_by_name',
                'acknowledgement_reference', 'acknowledgement_recorded_by'
            ]) IS DISTINCT FROM
               (to_jsonb(OLD) - ARRAY[
                'acknowledged_at', 'acknowledged_by_name',
                'acknowledgement_reference', 'acknowledgement_recorded_by'
            ]) THEN
                RAISE EXCEPTION 'Calibration restriction notice delivery evidence is immutable';
            END IF;
            IF OLD.acknowledged_at IS NOT NULL
               OR OLD.acknowledged_by_name IS NOT NULL
               OR OLD.acknowledgement_reference IS NOT NULL
               OR OLD.acknowledgement_recorded_by IS NOT NULL
               OR NEW.acknowledged_at IS NULL
               OR NEW.acknowledged_by_name IS NULL OR btrim(NEW.acknowledged_by_name) = ''
               OR NEW.acknowledgement_reference IS NULL OR btrim(NEW.acknowledgement_reference) = ''
               OR NEW.acknowledgement_recorded_by IS NULL
               OR NEW.acknowledged_at < NEW.sent_at THEN
                RAISE EXCEPTION 'Calibration restriction notice permits only one complete acknowledgement after delivery';
            END IF;
            RETURN NEW;
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER trg_equipment_calibration_restriction_notice_guard
        BEFORE UPDATE OR DELETE ON equipment_calibration_report_restriction_notices
        FOR EACH ROW
        EXECUTE FUNCTION guard_equipment_calibration_restriction_notice()
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION reject_equipment_calibration_impact_link_mutation()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION 'Calibration impact to nonconformity links are append-only and cannot be updated or deleted';
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER trg_equipment_calibration_impact_nc_append_only
        BEFORE UPDATE OR DELETE ON equipment_calibration_impact_nonconformities
        FOR EACH ROW
        EXECUTE FUNCTION reject_equipment_calibration_impact_link_mutation()
    """)


def downgrade() -> None:
    op.execute(
        "DROP TRIGGER IF EXISTS trg_equipment_calibration_impact_nc_append_only "
        "ON equipment_calibration_impact_nonconformities"
    )
    op.execute("DROP FUNCTION IF EXISTS reject_equipment_calibration_impact_link_mutation()")
    op.execute(
        "DROP TRIGGER IF EXISTS trg_equipment_calibration_restriction_notice_guard "
        "ON equipment_calibration_report_restriction_notices"
    )
    op.execute("DROP FUNCTION IF EXISTS guard_equipment_calibration_restriction_notice()")
    op.execute(
        "DROP TRIGGER IF EXISTS trg_equipment_calibration_report_restriction_guard "
        "ON equipment_calibration_report_restrictions"
    )
    op.execute("DROP FUNCTION IF EXISTS guard_equipment_calibration_report_restriction()")
    op.execute(
        "DROP TRIGGER IF EXISTS trg_equipment_calibration_impact_report_action_guard "
        "ON equipment_calibration_impact_report_actions"
    )
    op.execute("DROP FUNCTION IF EXISTS guard_equipment_calibration_impact_report_action()")
    op.execute(
        "DROP TRIGGER IF EXISTS trg_equipment_calibration_impact_assessment_guard "
        "ON equipment_calibration_impact_assessments"
    )
    op.execute("DROP FUNCTION IF EXISTS guard_equipment_calibration_impact_assessment()")
