"""Enforce laboratory reliability report review and approval lifecycle in PostgreSQL."""

from alembic import op

revision = "0183_lab_reliability_report_lifecycle_guard"
down_revision = "0182_lab_opto_report_lifecycle_database_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_laboratory_reliability_report_snapshot()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Reliability report history cannot be deleted; create a controlled revision instead';
            END IF;

            IF ROW(
                NEW.report_code, NEW.version, NEW.study_id, NEW.content,
                NEW.snapshot_sha256, NEW.supersedes_report_id,
                NEW.created_by, NEW.created_at
            ) IS DISTINCT FROM ROW(
                OLD.report_code, OLD.version, OLD.study_id, OLD.content,
                OLD.snapshot_sha256, OLD.supersedes_report_id,
                OLD.created_by, OLD.created_at
            ) THEN
                RAISE EXCEPTION 'Reliability report identity and snapshot are immutable; create a revision instead';
            END IF;

            IF NEW.revision_reason IS DISTINCT FROM OLD.revision_reason
               AND NOT (
                    OLD.status = 'technical_review'
                    AND NEW.status IN ('draft', 'technically_reviewed')
               ) THEN
                RAISE EXCEPTION 'Reliability report review reason can only change during a technical review decision';
            END IF;

            IF OLD.status = 'draft' AND NEW.status = 'technical_review' THEN
                IF NEW.technical_reviewed_by IS DISTINCT FROM OLD.technical_reviewed_by
                   OR NEW.technical_reviewed_at IS DISTINCT FROM OLD.technical_reviewed_at
                   OR NEW.approved_by IS DISTINCT FROM OLD.approved_by
                   OR NEW.approved_at IS DISTINCT FROM OLD.approved_at THEN
                    RAISE EXCEPTION 'Submitting a reliability report cannot alter review or approval evidence';
                END IF;
                RETURN NEW;
            END IF;

            IF OLD.status = 'technical_review' AND NEW.status = 'draft' THEN
                IF NEW.technical_reviewed_by IS DISTINCT FROM OLD.technical_reviewed_by
                   OR NEW.technical_reviewed_at IS DISTINCT FROM OLD.technical_reviewed_at
                   OR NEW.approved_by IS DISTINCT FROM OLD.approved_by
                   OR NEW.approved_at IS DISTINCT FROM OLD.approved_at THEN
                    RAISE EXCEPTION 'Rejected reliability review cannot create approval evidence';
                END IF;
                RETURN NEW;
            END IF;

            IF OLD.status = 'technical_review' AND NEW.status = 'technically_reviewed' THEN
                IF OLD.technical_reviewed_by IS NOT NULL
                   OR OLD.technical_reviewed_at IS NOT NULL
                   OR NEW.technical_reviewed_by IS NULL
                   OR NEW.technical_reviewed_by = NEW.created_by
                   OR NEW.technical_reviewed_at IS NULL
                   OR NEW.approved_by IS NOT NULL
                   OR NEW.approved_at IS NOT NULL THEN
                    RAISE EXCEPTION 'Reliability technical review requires an independent reviewer and timestamp';
                END IF;
                RETURN NEW;
            END IF;

            IF OLD.status = 'technically_reviewed' AND NEW.status = 'approved' THEN
                IF NEW.technical_reviewed_by IS DISTINCT FROM OLD.technical_reviewed_by
                   OR NEW.technical_reviewed_at IS DISTINCT FROM OLD.technical_reviewed_at
                   OR NEW.approved_by IS NULL
                   OR NEW.approved_by IN (NEW.created_by, NEW.technical_reviewed_by)
                   OR NEW.approved_at IS NULL THEN
                    RAISE EXCEPTION 'Reliability report approval requires a distinct independent approver and timestamp';
                END IF;
                RETURN NEW;
            END IF;

            IF OLD.status = 'approved' AND NEW.status = 'superseded' THEN
                IF NEW.technical_reviewed_by IS DISTINCT FROM OLD.technical_reviewed_by
                   OR NEW.technical_reviewed_at IS DISTINCT FROM OLD.technical_reviewed_at
                   OR NEW.approved_by IS DISTINCT FROM OLD.approved_by
                   OR NEW.approved_at IS DISTINCT FROM OLD.approved_at THEN
                    RAISE EXCEPTION 'Superseding a reliability report cannot alter its approval evidence';
                END IF;
                RETURN NEW;
            END IF;

            RAISE EXCEPTION 'Laboratory reliability report lifecycle transition is not permitted';
        END;
        $$;
    """)


def downgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_laboratory_reliability_report_snapshot()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Reliability report history cannot be deleted; create a controlled revision instead';
            END IF;
            IF OLD.report_code IS DISTINCT FROM NEW.report_code
                OR OLD.version IS DISTINCT FROM NEW.version
                OR OLD.study_id IS DISTINCT FROM NEW.study_id
                OR OLD.content IS DISTINCT FROM NEW.content
                OR OLD.snapshot_sha256 IS DISTINCT FROM NEW.snapshot_sha256
                OR OLD.revision_reason IS DISTINCT FROM NEW.revision_reason
                OR OLD.supersedes_report_id IS DISTINCT FROM NEW.supersedes_report_id
                OR OLD.created_by IS DISTINCT FROM NEW.created_by
                OR OLD.created_at IS DISTINCT FROM NEW.created_at
            THEN
                RAISE EXCEPTION 'Reliability report identity and snapshot are immutable; create a revision instead';
            END IF;
            RETURN NEW;
        END;
        $$;
    """)
