"""Protect IC optocoupler report snapshots and independent approval lifecycle."""

from alembic import op

revision = "0174_ic_opto_report_database_guard"
down_revision = "0173_task_measurement_link_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_ic_optocoupler_report_lifecycle()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'IC optocoupler report history cannot be deleted; create a controlled revision';
            END IF;

            IF ROW(
                NEW.report_code, NEW.version, NEW.product_id, NEW.lot_id,
                NEW.specification_revision, NEW.content, NEW.revision_reason,
                NEW.created_by, NEW.created_at
            ) IS DISTINCT FROM ROW(
                OLD.report_code, OLD.version, OLD.product_id, OLD.lot_id,
                OLD.specification_revision, OLD.content, OLD.revision_reason,
                OLD.created_by, OLD.created_at
            ) THEN
                RAISE EXCEPTION 'IC optocoupler report identity and snapshot are immutable; create a controlled revision';
            END IF;

            IF OLD.status = 'draft' AND NEW.status = 'technical_reviewed' THEN
                IF NEW.technical_reviewed_by IS NULL
                   OR NEW.technical_reviewed_by = NEW.created_by
                   OR NEW.technical_reviewed_at IS NULL
                   OR NEW.approved_by IS NOT NULL
                   OR NEW.approved_at IS NOT NULL THEN
                    RAISE EXCEPTION 'IC optocoupler technical review requires an independent reviewer and timestamp only';
                END IF;
                IF OLD.technical_reviewed_by IS NOT NULL
                   OR OLD.technical_reviewed_at IS NOT NULL
                   OR OLD.approved_by IS NOT NULL
                   OR OLD.approved_at IS NOT NULL THEN
                    RAISE EXCEPTION 'IC optocoupler report review metadata cannot be rewritten';
                END IF;
                RETURN NEW;
            END IF;

            IF OLD.status = 'technical_reviewed' AND NEW.status = 'approved' THEN
                IF NEW.technical_reviewed_by IS DISTINCT FROM OLD.technical_reviewed_by
                   OR NEW.technical_reviewed_at IS DISTINCT FROM OLD.technical_reviewed_at
                   OR NEW.approved_by IS NULL
                   OR NEW.approved_by IN (NEW.created_by, NEW.technical_reviewed_by)
                   OR NEW.approved_at IS NULL THEN
                    RAISE EXCEPTION 'IC optocoupler approval requires a distinct independent approver and timestamp';
                END IF;
                RETURN NEW;
            END IF;

            RAISE EXCEPTION 'IC optocoupler report lifecycle permits only draft -> technical_reviewed -> approved';
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_ic_optocoupler_report_lifecycle_guard
        BEFORE UPDATE OR DELETE ON ic_optocoupler_reports
        FOR EACH ROW
        EXECUTE FUNCTION guard_ic_optocoupler_report_lifecycle()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_ic_optocoupler_report_lifecycle_guard ON ic_optocoupler_reports")
    op.execute("DROP FUNCTION IF EXISTS guard_ic_optocoupler_report_lifecycle()")
