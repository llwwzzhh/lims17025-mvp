"""Protect IC reliability and package inspection report snapshots and approvals."""

from alembic import op

revision = "0175_ic_semiconductor_report_database_guard"
down_revision = "0174_ic_opto_report_database_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_ic_semiconductor_report_lifecycle()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION '% history cannot be deleted; create a controlled revision', TG_TABLE_NAME;
            END IF;

            IF (to_jsonb(OLD) - ARRAY[
                'status', 'technical_reviewed_by', 'technical_reviewed_at',
                'approved_by', 'approved_at'
            ]) IS DISTINCT FROM (to_jsonb(NEW) - ARRAY[
                'status', 'technical_reviewed_by', 'technical_reviewed_at',
                'approved_by', 'approved_at'
            ]) THEN
                RAISE EXCEPTION '% identity and snapshot are immutable; create a controlled revision', TG_TABLE_NAME;
            END IF;

            IF OLD.status = 'draft' AND NEW.status = 'technical_reviewed' THEN
                IF NEW.technical_reviewed_by IS NULL
                   OR NEW.technical_reviewed_by = NEW.created_by
                   OR NEW.technical_reviewed_at IS NULL
                   OR NEW.approved_by IS NOT NULL
                   OR NEW.approved_at IS NOT NULL
                   OR OLD.technical_reviewed_by IS NOT NULL
                   OR OLD.technical_reviewed_at IS NOT NULL
                   OR OLD.approved_by IS NOT NULL
                   OR OLD.approved_at IS NOT NULL THEN
                    RAISE EXCEPTION '% technical review requires a single independent reviewer and timestamp', TG_TABLE_NAME;
                END IF;
                RETURN NEW;
            END IF;

            IF OLD.status = 'technical_reviewed' AND NEW.status = 'approved' THEN
                IF NEW.technical_reviewed_by IS DISTINCT FROM OLD.technical_reviewed_by
                   OR NEW.technical_reviewed_at IS DISTINCT FROM OLD.technical_reviewed_at
                   OR NEW.approved_by IS NULL
                   OR NEW.approved_by IN (NEW.created_by, NEW.technical_reviewed_by)
                   OR NEW.approved_at IS NULL THEN
                    RAISE EXCEPTION '% approval requires a distinct independent approver and timestamp', TG_TABLE_NAME;
                END IF;
                RETURN NEW;
            END IF;

            RAISE EXCEPTION '% lifecycle permits only draft -> technical_reviewed -> approved', TG_TABLE_NAME;
        END;
        $$;
    """)
    for table, trigger in (
        ("ic_reliability_reports", "trg_ic_reliability_report_lifecycle_guard"),
        ("ic_package_inspection_reports", "trg_ic_package_report_lifecycle_guard"),
    ):
        op.execute(f"""
            CREATE TRIGGER {trigger}
            BEFORE UPDATE OR DELETE ON {table}
            FOR EACH ROW
            EXECUTE FUNCTION guard_ic_semiconductor_report_lifecycle()
        """)


def downgrade() -> None:
    for table, trigger in (
        ("ic_package_inspection_reports", "trg_ic_package_report_lifecycle_guard"),
        ("ic_reliability_reports", "trg_ic_reliability_report_lifecycle_guard"),
    ):
        op.execute(f"DROP TRIGGER IF EXISTS {trigger} ON {table}")
    op.execute("DROP FUNCTION IF EXISTS guard_ic_semiconductor_report_lifecycle()")
