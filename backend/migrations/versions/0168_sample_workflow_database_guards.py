"""Mirror sample aliquot, retention and disposition lifecycle guards in PostgreSQL."""

from alembic import op

revision = "0168_sample_workflow_database_guards"
down_revision = "0167_sample_custody_event_database_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_sample_aliquot_lifecycle()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Sample aliquots are controlled history and cannot be deleted';
            END IF;
            IF (to_jsonb(NEW) - ARRAY['status', 'approved_by', 'approved_at'])
               IS DISTINCT FROM
               (to_jsonb(OLD) - ARRAY['status', 'approved_by', 'approved_at']) THEN
                RAISE EXCEPTION 'Sample aliquot preparation identity and evidence are immutable';
            END IF;
            IF OLD.status = 'draft' AND NEW.status = 'available'
               AND NEW.approved_by IS NOT NULL AND NEW.approved_at IS NOT NULL THEN
                RETURN NEW;
            ELSIF OLD.status = 'available' AND NEW.status IN ('returned', 'disposed')
               AND NEW.approved_by IS NOT DISTINCT FROM OLD.approved_by
               AND NEW.approved_at IS NOT DISTINCT FROM OLD.approved_at THEN
                RETURN NEW;
            END IF;
            RAISE EXCEPTION 'Sample aliquot permits only draft-to-available approval and available-to-returned/disposed transitions';
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER trg_sample_aliquot_lifecycle_guard
        BEFORE UPDATE OR DELETE ON sample_aliquots
        FOR EACH ROW
        EXECUTE FUNCTION guard_sample_aliquot_lifecycle()
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_sample_retention_plan_lifecycle()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Sample retention plans are controlled history and cannot be deleted';
            END IF;
            IF OLD.status = 'draft' AND NEW.status = 'active' THEN
                IF (to_jsonb(NEW) - ARRAY['status', 'approved_by', 'approved_at'])
                   IS DISTINCT FROM
                   (to_jsonb(OLD) - ARRAY['status', 'approved_by', 'approved_at'])
                   OR NEW.approved_by IS NULL OR NEW.approved_at IS NULL THEN
                    RAISE EXCEPTION 'Retention plan approval must be complete and cannot change its scope';
                END IF;
                RETURN NEW;
            ELSIF OLD.status = 'active' AND NEW.status = 'superseded' THEN
                IF (to_jsonb(NEW) - ARRAY['status']) IS DISTINCT FROM
                   (to_jsonb(OLD) - ARRAY['status']) THEN
                    RAISE EXCEPTION 'Superseding a retention plan cannot change its evidence';
                END IF;
                RETURN NEW;
            ELSIF OLD.status = 'active' AND NEW.status = 'release_requested' THEN
                IF (to_jsonb(NEW) - ARRAY[
                    'status', 'release_requested_by', 'release_requested_at',
                    'release_request_reason', 'release_request_evidence'
                ]) IS DISTINCT FROM
                   (to_jsonb(OLD) - ARRAY[
                    'status', 'release_requested_by', 'release_requested_at',
                    'release_request_reason', 'release_request_evidence'
                ])
                   OR NEW.release_requested_by IS NULL
                   OR NEW.release_requested_at IS NULL
                   OR NEW.release_request_reason IS NULL OR btrim(NEW.release_request_reason) = ''
                   OR NEW.release_request_evidence IS NULL OR btrim(NEW.release_request_evidence) = '' THEN
                    RAISE EXCEPTION 'Retention release request must contain complete reason and evidence without changing plan scope';
                END IF;
                RETURN NEW;
            ELSIF OLD.status = 'release_requested' AND NEW.status = 'released' THEN
                IF (to_jsonb(NEW) - ARRAY[
                    'status', 'released_by', 'released_at', 'release_approval_evidence'
                ]) IS DISTINCT FROM
                   (to_jsonb(OLD) - ARRAY[
                    'status', 'released_by', 'released_at', 'release_approval_evidence'
                ])
                   OR NEW.released_by IS NULL OR NEW.released_at IS NULL
                   OR NEW.release_approval_evidence IS NULL OR btrim(NEW.release_approval_evidence) = '' THEN
                    RAISE EXCEPTION 'Retention release approval must contain complete independent approval evidence';
                END IF;
                RETURN NEW;
            ELSIF OLD.status = 'release_requested' AND NEW.status = 'active' THEN
                IF (to_jsonb(NEW) - ARRAY['status']) IS DISTINCT FROM
                   (to_jsonb(OLD) - ARRAY['status']) THEN
                    RAISE EXCEPTION 'Rejecting a retention release request cannot change plan evidence';
                END IF;
                RETURN NEW;
            END IF;
            RAISE EXCEPTION 'Sample retention plan has an invalid lifecycle transition';
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER trg_sample_retention_plan_lifecycle_guard
        BEFORE UPDATE OR DELETE ON sample_retention_plans
        FOR EACH ROW
        EXECUTE FUNCTION guard_sample_retention_plan_lifecycle()
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_sample_disposition_lifecycle()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Sample dispositions are controlled history and cannot be deleted';
            END IF;
            IF OLD.status = 'requested' AND NEW.status = 'approved' THEN
                IF (to_jsonb(NEW) - ARRAY['status', 'approved_by', 'approved_at'])
                   IS DISTINCT FROM
                   (to_jsonb(OLD) - ARRAY['status', 'approved_by', 'approved_at'])
                   OR NEW.approved_by IS NULL OR NEW.approved_at IS NULL THEN
                    RAISE EXCEPTION 'Sample disposition approval must be complete and cannot change the request';
                END IF;
                RETURN NEW;
            ELSIF OLD.status = 'approved' AND NEW.status = 'completed' THEN
                IF (to_jsonb(NEW) - ARRAY['status', 'completed_by', 'completed_at', 'completion_evidence'])
                   IS DISTINCT FROM
                   (to_jsonb(OLD) - ARRAY['status', 'completed_by', 'completed_at', 'completion_evidence'])
                   OR NEW.completed_by IS NULL OR NEW.completed_at IS NULL
                   OR NEW.completion_evidence IS NULL OR btrim(NEW.completion_evidence) = '' THEN
                    RAISE EXCEPTION 'Sample disposition completion requires complete evidence without changing the approved request';
                END IF;
                RETURN NEW;
            ELSIF OLD.status = 'requested' AND NEW.status = 'rejected' THEN
                IF (to_jsonb(NEW) - ARRAY['status', 'rejected_by', 'rejected_at', 'rejection_reason'])
                   IS DISTINCT FROM
                   (to_jsonb(OLD) - ARRAY['status', 'rejected_by', 'rejected_at', 'rejection_reason'])
                   OR NEW.rejected_by IS NULL OR NEW.rejected_at IS NULL
                   OR NEW.rejection_reason IS NULL OR btrim(NEW.rejection_reason) = '' THEN
                    RAISE EXCEPTION 'Sample disposition rejection requires a recorded reviewer, time and reason';
                END IF;
                RETURN NEW;
            END IF;
            RAISE EXCEPTION 'Sample disposition has an invalid lifecycle transition';
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER trg_sample_disposition_lifecycle_guard
        BEFORE UPDATE OR DELETE ON sample_dispositions
        FOR EACH ROW
        EXECUTE FUNCTION guard_sample_disposition_lifecycle()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_sample_disposition_lifecycle_guard ON sample_dispositions")
    op.execute("DROP FUNCTION IF EXISTS guard_sample_disposition_lifecycle()")
    op.execute("DROP TRIGGER IF EXISTS trg_sample_retention_plan_lifecycle_guard ON sample_retention_plans")
    op.execute("DROP FUNCTION IF EXISTS guard_sample_retention_plan_lifecycle()")
    op.execute("DROP TRIGGER IF EXISTS trg_sample_aliquot_lifecycle_guard ON sample_aliquots")
    op.execute("DROP FUNCTION IF EXISTS guard_sample_aliquot_lifecycle()")
