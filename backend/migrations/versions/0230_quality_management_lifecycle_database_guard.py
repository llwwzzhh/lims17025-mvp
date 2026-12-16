"""Enforce internal audit and management review lifecycle at the database boundary."""

from alembic import op

revision = "0230_quality_management_lifecycle_database_guard"
down_revision = "0229_lab_reliability_notice_lifecycle_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_internal_audit_lifecycle()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Internal audit history cannot be deleted';
            END IF;

            IF TG_OP = 'INSERT' THEN
                IF NEW.status <> 'planned'
                   OR NEW.created_by IS NULL OR NEW.created_by <= 0
                   OR NEW.lead_auditor_id IS NULL OR NEW.lead_auditor_id <= 0
                   OR NEW.created_by = NEW.lead_auditor_id
                   OR NEW.auditor_ids IS NULL
                   OR json_typeof(NEW.auditor_ids) <> 'array'
                   OR NEW.planned_start IS NULL OR NEW.planned_end IS NULL
                   OR NEW.planned_end <= NEW.planned_start
                   OR NEW.completed_at IS NOT NULL
                   OR NEW.approved_by IS NOT NULL
                   OR NEW.approved_at IS NOT NULL THEN
                    RAISE EXCEPTION 'New internal audit must begin as a valid planned audit without completion or approval provenance';
                END IF;

                IF EXISTS (
                    SELECT 1
                      FROM json_array_elements_text(NEW.auditor_ids) AS roster(user_id)
                     WHERE roster.user_id IS NULL OR roster.user_id !~ '^[1-9][0-9]*
                ) OR EXISTS (
                    SELECT 1
                      FROM json_array_elements_text(NEW.auditor_ids) AS roster(user_id)
                     GROUP BY roster.user_id
                    HAVING count(*) > 1
                ) OR EXISTS (
                    SELECT 1
                      FROM json_array_elements_text(NEW.auditor_ids) AS roster(user_id)
                     WHERE roster.user_id::bigint = NEW.lead_auditor_id
                ) THEN
                    RAISE EXCEPTION 'Internal audit roster must contain unique positive users and exclude the lead auditor';
                END IF;
                RETURN NEW;
            END IF;

            IF OLD.status = 'planned' AND NEW.status = 'completed' THEN
                IF (to_jsonb(OLD) - ARRAY['status', 'findings', 'conclusion', 'completed_at'])
                   IS DISTINCT FROM
                   (to_jsonb(NEW) - ARRAY['status', 'findings', 'conclusion', 'completed_at'])
                   OR OLD.completed_at IS NOT NULL
                   OR NEW.completed_at IS NULL
                   OR NEW.findings IS NULL
                   OR json_typeof(NEW.findings) <> 'array'
                   OR NULLIF(BTRIM(NEW.conclusion), '') IS NULL
                   OR NEW.approved_by IS NOT NULL
                   OR NEW.approved_at IS NOT NULL THEN
                    RAISE EXCEPTION 'Internal audit completion may record findings and conclusion once while preserving the approved plan and without approval provenance';
                END IF;
                RETURN NEW;
            END IF;

            IF OLD.status = 'completed' AND NEW.status = 'approved' THEN
                IF (to_jsonb(OLD) - ARRAY['status', 'approved_by', 'approved_at'])
                   IS DISTINCT FROM
                   (to_jsonb(NEW) - ARRAY['status', 'approved_by', 'approved_at'])
                   OR OLD.approved_by IS NOT NULL
                   OR OLD.approved_at IS NOT NULL
                   OR NEW.approved_by IS NULL OR NEW.approved_by <= 0
                   OR NEW.approved_by IN (NEW.created_by, NEW.lead_auditor_id)
                   OR NEW.auditor_ids::jsonb @> jsonb_build_array(NEW.approved_by)
                   OR NEW.approved_at IS NULL
                   OR NEW.completed_at IS NULL THEN
                    RAISE EXCEPTION 'Internal audit approval requires an independent reviewer and immutable completed findings';
                END IF;
                RETURN NEW;
            END IF;

            RAISE EXCEPTION 'Internal audit only permits planned -> completed -> approved lifecycle transitions';
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_internal_audit_lifecycle_guard
        BEFORE INSERT OR UPDATE OR DELETE ON internal_audits
        FOR EACH ROW
        EXECUTE FUNCTION guard_internal_audit_lifecycle()
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_management_review_lifecycle()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Management review history cannot be deleted';
            END IF;

            IF TG_OP = 'INSERT' THEN
                IF NEW.status <> 'draft'
                   OR NEW.prepared_by IS NULL OR NEW.prepared_by <= 0
                   OR NEW.participants IS NULL
                   OR json_typeof(NEW.participants) <> 'array'
                   OR NEW.inputs IS NULL OR json_typeof(NEW.inputs) <> 'object'
                   OR NEW.outputs IS NULL OR json_typeof(NEW.outputs) <> 'object'
                   OR NEW.action_items IS NULL
                   OR json_typeof(NEW.action_items) <> 'array'
                   OR json_array_length(NEW.action_items) = 0
                   OR NOT EXISTS (SELECT 1 FROM json_each(NEW.inputs))
                   OR NOT EXISTS (SELECT 1 FROM json_each(NEW.outputs))
                   OR NULLIF(BTRIM(NEW.conclusion), '') IS NULL
                   OR NEW.review_date IS NULL
                   OR NEW.period_start IS NULL OR NEW.period_end IS NULL
                   OR NEW.period_end < NEW.period_start
                   OR NEW.approved_by IS NOT NULL
                   OR NEW.approved_at IS NOT NULL THEN
                    RAISE EXCEPTION 'New management review must begin as a complete draft without approval provenance';
                END IF;

                IF EXISTS (
                    SELECT 1
                      FROM json_array_elements_text(NEW.participants) AS participant(user_id)
                     WHERE participant.user_id IS NULL OR participant.user_id !~ '^[1-9][0-9]*
                ) OR EXISTS (
                    SELECT 1
                      FROM json_array_elements_text(NEW.participants) AS participant(user_id)
                     GROUP BY participant.user_id
                    HAVING count(*) > 1
                ) OR EXISTS (
                    SELECT 1
                      FROM json_array_elements_text(NEW.participants) AS participant(user_id)
                     WHERE participant.user_id::bigint = NEW.prepared_by
                ) THEN
                    RAISE EXCEPTION 'Management review participants must be unique positive users and exclude the preparer';
                END IF;
                RETURN NEW;
            END IF;

            IF OLD.status = 'draft' AND NEW.status = 'approved' THEN
                IF (to_jsonb(OLD) - ARRAY['status', 'approved_by', 'approved_at'])
                   IS DISTINCT FROM
                   (to_jsonb(NEW) - ARRAY['status', 'approved_by', 'approved_at'])
                   OR OLD.approved_by IS NOT NULL
                   OR OLD.approved_at IS NOT NULL
                   OR NEW.approved_by IS NULL OR NEW.approved_by <= 0
                   OR NEW.approved_by = NEW.prepared_by
                   OR NEW.participants::jsonb @> jsonb_build_array(NEW.approved_by)
                   OR NEW.approved_at IS NULL THEN
                    RAISE EXCEPTION 'Management review approval requires a distinct reviewer and immutable review content';
                END IF;
                RETURN NEW;
            END IF;

            RAISE EXCEPTION 'Management review only permits draft -> approved lifecycle transition';
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_management_review_lifecycle_guard
        BEFORE INSERT OR UPDATE OR DELETE ON management_reviews
        FOR EACH ROW
        EXECUTE FUNCTION guard_management_review_lifecycle()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_management_review_lifecycle_guard ON management_reviews")
    op.execute("DROP FUNCTION IF EXISTS guard_management_review_lifecycle()")
    op.execute("DROP TRIGGER IF EXISTS trg_internal_audit_lifecycle_guard ON internal_audits")
    op.execute("DROP FUNCTION IF EXISTS guard_internal_audit_lifecycle()")

                ) OR EXISTS (
                    SELECT 1
                      FROM json_array_elements_text(NEW.auditor_ids) AS roster(user_id)
                     GROUP BY roster.user_id
                    HAVING count(*) > 1
                ) OR EXISTS (
                    SELECT 1
                      FROM json_array_elements_text(NEW.auditor_ids) AS roster(user_id)
                     WHERE roster.user_id::bigint = NEW.lead_auditor_id
                ) THEN
                    RAISE EXCEPTION 'Internal audit roster must contain unique positive users and exclude the lead auditor';
                END IF;
                RETURN NEW;
            END IF;

            IF OLD.status = 'planned' AND NEW.status = 'completed' THEN
                IF (to_jsonb(OLD) - ARRAY['status', 'findings', 'conclusion', 'completed_at'])
                   IS DISTINCT FROM
                   (to_jsonb(NEW) - ARRAY['status', 'findings', 'conclusion', 'completed_at'])
                   OR OLD.completed_at IS NOT NULL
                   OR NEW.completed_at IS NULL
                   OR NEW.findings IS NULL
                   OR json_typeof(NEW.findings) <> 'array'
                   OR NULLIF(BTRIM(NEW.conclusion), '') IS NULL
                   OR NEW.approved_by IS NOT NULL
                   OR NEW.approved_at IS NOT NULL THEN
                    RAISE EXCEPTION 'Internal audit completion may record findings and conclusion once while preserving the approved plan and without approval provenance';
                END IF;
                RETURN NEW;
            END IF;

            IF OLD.status = 'completed' AND NEW.status = 'approved' THEN
                IF (to_jsonb(OLD) - ARRAY['status', 'approved_by', 'approved_at'])
                   IS DISTINCT FROM
                   (to_jsonb(NEW) - ARRAY['status', 'approved_by', 'approved_at'])
                   OR OLD.approved_by IS NOT NULL
                   OR OLD.approved_at IS NOT NULL
                   OR NEW.approved_by IS NULL OR NEW.approved_by <= 0
                   OR NEW.approved_by IN (NEW.created_by, NEW.lead_auditor_id)
                   OR NEW.auditor_ids::jsonb @> jsonb_build_array(NEW.approved_by)
                   OR NEW.approved_at IS NULL
                   OR NEW.completed_at IS NULL THEN
                    RAISE EXCEPTION 'Internal audit approval requires an independent reviewer and immutable completed findings';
                END IF;
                RETURN NEW;
            END IF;

            RAISE EXCEPTION 'Internal audit only permits planned -> completed -> approved lifecycle transitions';
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_internal_audit_lifecycle_guard
        BEFORE INSERT OR UPDATE OR DELETE ON internal_audits
        FOR EACH ROW
        EXECUTE FUNCTION guard_internal_audit_lifecycle()
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_management_review_lifecycle()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Management review history cannot be deleted';
            END IF;

            IF TG_OP = 'INSERT' THEN
                IF NEW.status <> 'draft'
                   OR NEW.prepared_by IS NULL OR NEW.prepared_by <= 0
                   OR NEW.participants IS NULL
                   OR json_typeof(NEW.participants) <> 'array'
                   OR NEW.inputs IS NULL OR json_typeof(NEW.inputs) <> 'object'
                   OR NEW.outputs IS NULL OR json_typeof(NEW.outputs) <> 'object'
                   OR NEW.action_items IS NULL
                   OR json_typeof(NEW.action_items) <> 'array'
                   OR json_array_length(NEW.action_items) = 0
                   OR NOT EXISTS (SELECT 1 FROM json_each(NEW.inputs))
                   OR NOT EXISTS (SELECT 1 FROM json_each(NEW.outputs))
                   OR NULLIF(BTRIM(NEW.conclusion), '') IS NULL
                   OR NEW.review_date IS NULL
                   OR NEW.period_start IS NULL OR NEW.period_end IS NULL
                   OR NEW.period_end < NEW.period_start
                   OR NEW.approved_by IS NOT NULL
                   OR NEW.approved_at IS NOT NULL THEN
                    RAISE EXCEPTION 'New management review must begin as a complete draft without approval provenance';
                END IF;

                IF EXISTS (
                    SELECT 1
                      FROM json_array_elements_text(NEW.participants) AS participant(user_id)
                     WHERE participant.user_id !~ '^[1-9][0-9]*$'
                ) OR EXISTS (
                    SELECT 1
                      FROM json_array_elements_text(NEW.participants) AS participant(user_id)
                     GROUP BY participant.user_id
                    HAVING count(*) > 1
                ) OR EXISTS (
                    SELECT 1
                      FROM json_array_elements_text(NEW.participants) AS participant(user_id)
                     WHERE participant.user_id::bigint = NEW.prepared_by
                ) THEN
                    RAISE EXCEPTION 'Management review participants must be unique positive users and exclude the preparer';
                END IF;
                RETURN NEW;
            END IF;

            IF OLD.status = 'draft' AND NEW.status = 'approved' THEN
                IF (to_jsonb(OLD) - ARRAY['status', 'approved_by', 'approved_at'])
                   IS DISTINCT FROM
                   (to_jsonb(NEW) - ARRAY['status', 'approved_by', 'approved_at'])
                   OR OLD.approved_by IS NOT NULL
                   OR OLD.approved_at IS NOT NULL
                   OR NEW.approved_by IS NULL OR NEW.approved_by <= 0
                   OR NEW.approved_by = NEW.prepared_by
                   OR NEW.participants::jsonb @> jsonb_build_array(NEW.approved_by)
                   OR NEW.approved_at IS NULL THEN
                    RAISE EXCEPTION 'Management review approval requires a distinct reviewer and immutable review content';
                END IF;
                RETURN NEW;
            END IF;

            RAISE EXCEPTION 'Management review only permits draft -> approved lifecycle transition';
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_management_review_lifecycle_guard
        BEFORE INSERT OR UPDATE OR DELETE ON management_reviews
        FOR EACH ROW
        EXECUTE FUNCTION guard_management_review_lifecycle()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_management_review_lifecycle_guard ON management_reviews")
    op.execute("DROP FUNCTION IF EXISTS guard_management_review_lifecycle()")
    op.execute("DROP TRIGGER IF EXISTS trg_internal_audit_lifecycle_guard ON internal_audits")
    op.execute("DROP FUNCTION IF EXISTS guard_internal_audit_lifecycle()")

                ) OR EXISTS (
                    SELECT 1
                      FROM json_array_elements_text(NEW.participants) AS participant(user_id)
                     GROUP BY participant.user_id
                    HAVING count(*) > 1
                ) OR EXISTS (
                    SELECT 1
                      FROM json_array_elements_text(NEW.participants) AS participant(user_id)
                     WHERE participant.user_id::bigint = NEW.prepared_by
                ) THEN
                    RAISE EXCEPTION 'Management review participants must be unique positive users and exclude the preparer';
                END IF;
                RETURN NEW;
            END IF;

            IF OLD.status = 'draft' AND NEW.status = 'approved' THEN
                IF (to_jsonb(OLD) - ARRAY['status', 'approved_by', 'approved_at'])
                   IS DISTINCT FROM
                   (to_jsonb(NEW) - ARRAY['status', 'approved_by', 'approved_at'])
                   OR OLD.approved_by IS NOT NULL
                   OR OLD.approved_at IS NOT NULL
                   OR NEW.approved_by IS NULL OR NEW.approved_by <= 0
                   OR NEW.approved_by = NEW.prepared_by
                   OR NEW.participants::jsonb @> jsonb_build_array(NEW.approved_by)
                   OR NEW.approved_at IS NULL THEN
                    RAISE EXCEPTION 'Management review approval requires a distinct reviewer and immutable review content';
                END IF;
                RETURN NEW;
            END IF;

            RAISE EXCEPTION 'Management review only permits draft -> approved lifecycle transition';
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_management_review_lifecycle_guard
        BEFORE INSERT OR UPDATE OR DELETE ON management_reviews
        FOR EACH ROW
        EXECUTE FUNCTION guard_management_review_lifecycle()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_management_review_lifecycle_guard ON management_reviews")
    op.execute("DROP FUNCTION IF EXISTS guard_management_review_lifecycle()")
    op.execute("DROP TRIGGER IF EXISTS trg_internal_audit_lifecycle_guard ON internal_audits")
    op.execute("DROP FUNCTION IF EXISTS guard_internal_audit_lifecycle()")

                ) OR EXISTS (
                    SELECT 1
                      FROM json_array_elements_text(NEW.auditor_ids) AS roster(user_id)
                     GROUP BY roster.user_id
                    HAVING count(*) > 1
                ) OR EXISTS (
                    SELECT 1
                      FROM json_array_elements_text(NEW.auditor_ids) AS roster(user_id)
                     WHERE roster.user_id::bigint = NEW.lead_auditor_id
                ) THEN
                    RAISE EXCEPTION 'Internal audit roster must contain unique positive users and exclude the lead auditor';
                END IF;
                RETURN NEW;
            END IF;

            IF OLD.status = 'planned' AND NEW.status = 'completed' THEN
                IF (to_jsonb(OLD) - ARRAY['status', 'findings', 'conclusion', 'completed_at'])
                   IS DISTINCT FROM
                   (to_jsonb(NEW) - ARRAY['status', 'findings', 'conclusion', 'completed_at'])
                   OR OLD.completed_at IS NOT NULL
                   OR NEW.completed_at IS NULL
                   OR NEW.findings IS NULL
                   OR json_typeof(NEW.findings) <> 'array'
                   OR NULLIF(BTRIM(NEW.conclusion), '') IS NULL
                   OR NEW.approved_by IS NOT NULL
                   OR NEW.approved_at IS NOT NULL THEN
                    RAISE EXCEPTION 'Internal audit completion may record findings and conclusion once while preserving the approved plan and without approval provenance';
                END IF;
                RETURN NEW;
            END IF;

            IF OLD.status = 'completed' AND NEW.status = 'approved' THEN
                IF (to_jsonb(OLD) - ARRAY['status', 'approved_by', 'approved_at'])
                   IS DISTINCT FROM
                   (to_jsonb(NEW) - ARRAY['status', 'approved_by', 'approved_at'])
                   OR OLD.approved_by IS NOT NULL
                   OR OLD.approved_at IS NOT NULL
                   OR NEW.approved_by IS NULL OR NEW.approved_by <= 0
                   OR NEW.approved_by IN (NEW.created_by, NEW.lead_auditor_id)
                   OR NEW.auditor_ids::jsonb @> jsonb_build_array(NEW.approved_by)
                   OR NEW.approved_at IS NULL
                   OR NEW.completed_at IS NULL THEN
                    RAISE EXCEPTION 'Internal audit approval requires an independent reviewer and immutable completed findings';
                END IF;
                RETURN NEW;
            END IF;

            RAISE EXCEPTION 'Internal audit only permits planned -> completed -> approved lifecycle transitions';
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_internal_audit_lifecycle_guard
        BEFORE INSERT OR UPDATE OR DELETE ON internal_audits
        FOR EACH ROW
        EXECUTE FUNCTION guard_internal_audit_lifecycle()
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_management_review_lifecycle()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Management review history cannot be deleted';
            END IF;

            IF TG_OP = 'INSERT' THEN
                IF NEW.status <> 'draft'
                   OR NEW.prepared_by IS NULL OR NEW.prepared_by <= 0
                   OR NEW.participants IS NULL
                   OR json_typeof(NEW.participants) <> 'array'
                   OR NEW.inputs IS NULL OR json_typeof(NEW.inputs) <> 'object'
                   OR NEW.outputs IS NULL OR json_typeof(NEW.outputs) <> 'object'
                   OR NEW.action_items IS NULL
                   OR json_typeof(NEW.action_items) <> 'array'
                   OR json_array_length(NEW.action_items) = 0
                   OR NOT EXISTS (SELECT 1 FROM json_each(NEW.inputs))
                   OR NOT EXISTS (SELECT 1 FROM json_each(NEW.outputs))
                   OR NULLIF(BTRIM(NEW.conclusion), '') IS NULL
                   OR NEW.review_date IS NULL
                   OR NEW.period_start IS NULL OR NEW.period_end IS NULL
                   OR NEW.period_end < NEW.period_start
                   OR NEW.approved_by IS NOT NULL
                   OR NEW.approved_at IS NOT NULL THEN
                    RAISE EXCEPTION 'New management review must begin as a complete draft without approval provenance';
                END IF;

                IF EXISTS (
                    SELECT 1
                      FROM json_array_elements_text(NEW.participants) AS participant(user_id)
                     WHERE participant.user_id !~ '^[1-9][0-9]*$'
                ) OR EXISTS (
                    SELECT 1
                      FROM json_array_elements_text(NEW.participants) AS participant(user_id)
                     GROUP BY participant.user_id
                    HAVING count(*) > 1
                ) OR EXISTS (
                    SELECT 1
                      FROM json_array_elements_text(NEW.participants) AS participant(user_id)
                     WHERE participant.user_id::bigint = NEW.prepared_by
                ) THEN
                    RAISE EXCEPTION 'Management review participants must be unique positive users and exclude the preparer';
                END IF;
                RETURN NEW;
            END IF;

            IF OLD.status = 'draft' AND NEW.status = 'approved' THEN
                IF (to_jsonb(OLD) - ARRAY['status', 'approved_by', 'approved_at'])
                   IS DISTINCT FROM
                   (to_jsonb(NEW) - ARRAY['status', 'approved_by', 'approved_at'])
                   OR OLD.approved_by IS NOT NULL
                   OR OLD.approved_at IS NOT NULL
                   OR NEW.approved_by IS NULL OR NEW.approved_by <= 0
                   OR NEW.approved_by = NEW.prepared_by
                   OR NEW.participants::jsonb @> jsonb_build_array(NEW.approved_by)
                   OR NEW.approved_at IS NULL THEN
                    RAISE EXCEPTION 'Management review approval requires a distinct reviewer and immutable review content';
                END IF;
                RETURN NEW;
            END IF;

            RAISE EXCEPTION 'Management review only permits draft -> approved lifecycle transition';
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_management_review_lifecycle_guard
        BEFORE INSERT OR UPDATE OR DELETE ON management_reviews
        FOR EACH ROW
        EXECUTE FUNCTION guard_management_review_lifecycle()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_management_review_lifecycle_guard ON management_reviews")
    op.execute("DROP FUNCTION IF EXISTS guard_management_review_lifecycle()")
    op.execute("DROP TRIGGER IF EXISTS trg_internal_audit_lifecycle_guard ON internal_audits")
    op.execute("DROP FUNCTION IF EXISTS guard_internal_audit_lifecycle()")
