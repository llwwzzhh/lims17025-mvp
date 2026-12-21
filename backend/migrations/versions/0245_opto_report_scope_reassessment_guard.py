"""Permit only sealed technical-scope reassessment on draft report revisions."""

from alembic import op

revision = "0245_opto_report_scope_reassessment_guard"
down_revision = "0244_capa_clock_timestamp_guards"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_laboratory_optocoupler_report_snapshot()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Laboratory optocoupler report history cannot be deleted; create a controlled revision';
            END IF;

            -- A draft replacement report may receive a fresh internal-scope
            -- reassessment after its corrected observation has been independently
            -- approved. Permit only the assessment object and its newly sealed
            -- digest to change; every source observation, report identity,
            -- correction lineage and lifecycle field remains immutable.
            IF OLD.status = 'draft' AND NEW.status = 'draft'
               AND ROW(
                    NEW.report_code, NEW.version, NEW.sample_id, NEW.product_id,
                    NEW.specification_revision, NEW.revision_reason,
                    NEW.supersedes_report_id, NEW.created_by, NEW.created_at,
                    NEW.technical_reviewed_by, NEW.technical_reviewed_at,
                    NEW.approved_by, NEW.approved_at, NEW.recall_reason
               ) IS NOT DISTINCT FROM ROW(
                    OLD.report_code, OLD.version, OLD.sample_id, OLD.product_id,
                    OLD.specification_revision, OLD.revision_reason,
                    OLD.supersedes_report_id, OLD.created_by, OLD.created_at,
                    OLD.technical_reviewed_by, OLD.technical_reviewed_at,
                    OLD.approved_by, OLD.approved_at, OLD.recall_reason
               )
               AND (NEW.content::jsonb - 'technical_scope_assessment' - 'snapshot_sha256')
                   IS NOT DISTINCT FROM
                   (OLD.content::jsonb - 'technical_scope_assessment' - 'snapshot_sha256')
               AND NEW.content::jsonb->'technical_scope_assessment'
                   IS DISTINCT FROM OLD.content::jsonb->'technical_scope_assessment'
               AND NEW.content->>'snapshot_sha256' ~ '^[0-9a-f]{64}$'
               AND OLD.content->>'snapshot_sha256' ~ '^[0-9a-f]{64}$'
            THEN
                RETURN NEW;
            END IF;

            IF ROW(
                NEW.report_code, NEW.version, NEW.sample_id, NEW.product_id,
                NEW.specification_revision, NEW.content::text, NEW.revision_reason,
                NEW.supersedes_report_id, NEW.created_by, NEW.created_at
            ) IS DISTINCT FROM ROW(
                OLD.report_code, OLD.version, OLD.sample_id, OLD.product_id,
                OLD.specification_revision, OLD.content::text, OLD.revision_reason,
                OLD.supersedes_report_id, OLD.created_by, OLD.created_at
            ) THEN
                -- revision_reason is lifecycle evidence only during a documented review rejection/decision.
                IF NOT (
                    OLD.status = 'technical_review'
                    AND NEW.status IN ('draft', 'technically_reviewed')
                    AND ROW(
                        NEW.report_code, NEW.version, NEW.sample_id, NEW.product_id,
                        NEW.specification_revision, NEW.content::text, NEW.supersedes_report_id,
                        NEW.created_by, NEW.created_at
                    ) IS NOT DISTINCT FROM ROW(
                        OLD.report_code, OLD.version, OLD.sample_id, OLD.product_id,
                        OLD.specification_revision, OLD.content::text, OLD.supersedes_report_id,
                        OLD.created_by, OLD.created_at
                    )
                ) THEN
                    RAISE EXCEPTION 'Laboratory optocoupler report identity and snapshot are immutable';
                END IF;
            END IF;

            IF OLD.status = 'draft' AND NEW.status = 'technical_review' THEN
                IF NEW.technical_reviewed_by IS DISTINCT FROM OLD.technical_reviewed_by
                   OR NEW.technical_reviewed_at IS DISTINCT FROM OLD.technical_reviewed_at
                   OR NEW.approved_by IS DISTINCT FROM OLD.approved_by
                   OR NEW.approved_at IS DISTINCT FROM OLD.approved_at
                   OR NEW.recall_reason IS DISTINCT FROM OLD.recall_reason THEN
                    RAISE EXCEPTION 'Submitting a report for technical review cannot alter review or approval evidence';
                END IF;
                RETURN NEW;
            END IF;

            IF OLD.status = 'technical_review' AND NEW.status = 'draft' THEN
                IF NEW.technical_reviewed_by IS DISTINCT FROM OLD.technical_reviewed_by
                   OR NEW.technical_reviewed_at IS DISTINCT FROM OLD.technical_reviewed_at
                   OR NEW.approved_by IS DISTINCT FROM OLD.approved_by
                   OR NEW.approved_at IS DISTINCT FROM OLD.approved_at
                   OR NEW.recall_reason IS DISTINCT FROM OLD.recall_reason THEN
                    RAISE EXCEPTION 'Rejected technical review cannot create approval evidence';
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
                   OR NEW.approved_at IS NOT NULL
                   OR NEW.recall_reason IS DISTINCT FROM OLD.recall_reason THEN
                    RAISE EXCEPTION 'Technical review acceptance requires an independent reviewer and timestamp';
                END IF;
                RETURN NEW;
            END IF;

            IF OLD.status = 'technically_reviewed' AND NEW.status = 'approved' THEN
                IF NEW.technical_reviewed_by IS DISTINCT FROM OLD.technical_reviewed_by
                   OR NEW.technical_reviewed_at IS DISTINCT FROM OLD.technical_reviewed_at
                   OR NEW.approved_by IS NULL
                   OR NEW.approved_by IN (NEW.created_by, NEW.technical_reviewed_by)
                   OR NEW.approved_at IS NULL
                   OR NEW.recall_reason IS DISTINCT FROM OLD.recall_reason THEN
                    RAISE EXCEPTION 'Report approval requires a distinct independent approver and timestamp';
                END IF;
                RETURN NEW;
            END IF;

            IF OLD.status = 'approved' AND NEW.status = 'superseded' THEN
                IF NEW.technical_reviewed_by IS DISTINCT FROM OLD.technical_reviewed_by
                   OR NEW.technical_reviewed_at IS DISTINCT FROM OLD.technical_reviewed_at
                   OR NEW.approved_by IS DISTINCT FROM OLD.approved_by
                   OR NEW.approved_at IS DISTINCT FROM OLD.approved_at
                   OR NEW.recall_reason IS DISTINCT FROM OLD.recall_reason THEN
                    RAISE EXCEPTION 'Superseding a report cannot alter its approval evidence';
                END IF;
                RETURN NEW;
            END IF;

            IF OLD.status IN ('approved', 'superseded') AND NEW.status = 'recalled' THEN
                IF NEW.technical_reviewed_by IS DISTINCT FROM OLD.technical_reviewed_by
                   OR NEW.technical_reviewed_at IS DISTINCT FROM OLD.technical_reviewed_at
                   OR NEW.approved_by IS DISTINCT FROM OLD.approved_by
                   OR NEW.approved_at IS DISTINCT FROM OLD.approved_at
                   OR NEW.recall_reason IS NULL
                   OR length(btrim(NEW.recall_reason)) < 10
                   OR NOT EXISTS (
                        SELECT 1 FROM laboratory_optocoupler_report_deliveries
                         WHERE report_id = OLD.id
                   ) THEN
                    RAISE EXCEPTION 'Report recall requires a specific reason and must preserve review and approval evidence';
                END IF;
                RETURN NEW;
            END IF;

            RAISE EXCEPTION 'Laboratory optocoupler report lifecycle transition is not permitted';
        END;
        $$;
    """)


def downgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_laboratory_optocoupler_report_snapshot()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Laboratory optocoupler report history cannot be deleted; create a controlled revision';
            END IF;
            IF ROW(
                NEW.report_code, NEW.version, NEW.sample_id, NEW.product_id,
                NEW.specification_revision, NEW.content::text, NEW.revision_reason,
                NEW.supersedes_report_id, NEW.created_by, NEW.created_at
            ) IS DISTINCT FROM ROW(
                OLD.report_code, OLD.version, OLD.sample_id, OLD.product_id,
                OLD.specification_revision, OLD.content::text, OLD.revision_reason,
                OLD.supersedes_report_id, OLD.created_by, OLD.created_at
            ) THEN
                IF NOT (
                    OLD.status = 'technical_review'
                    AND NEW.status IN ('draft', 'technically_reviewed')
                    AND ROW(
                        NEW.report_code, NEW.version, NEW.sample_id, NEW.product_id,
                        NEW.specification_revision, NEW.content::text, NEW.supersedes_report_id,
                        NEW.created_by, NEW.created_at
                    ) IS NOT DISTINCT FROM ROW(
                        OLD.report_code, OLD.version, OLD.sample_id, OLD.product_id,
                        OLD.specification_revision, OLD.content::text, OLD.supersedes_report_id,
                        OLD.created_by, OLD.created_at
                    )
                ) THEN
                    RAISE EXCEPTION 'Laboratory optocoupler report identity and snapshot are immutable';
                END IF;
            END IF;
            IF OLD.status = 'draft' AND NEW.status = 'technical_review' THEN
                IF NEW.technical_reviewed_by IS DISTINCT FROM OLD.technical_reviewed_by
                   OR NEW.technical_reviewed_at IS DISTINCT FROM OLD.technical_reviewed_at
                   OR NEW.approved_by IS DISTINCT FROM OLD.approved_by
                   OR NEW.approved_at IS DISTINCT FROM OLD.approved_at
                   OR NEW.recall_reason IS DISTINCT FROM OLD.recall_reason THEN
                    RAISE EXCEPTION 'Submitting a report for technical review cannot alter review or approval evidence';
                END IF;
                RETURN NEW;
            END IF;
            IF OLD.status = 'technical_review' AND NEW.status = 'draft' THEN
                IF NEW.technical_reviewed_by IS DISTINCT FROM OLD.technical_reviewed_by
                   OR NEW.technical_reviewed_at IS DISTINCT FROM OLD.technical_reviewed_at
                   OR NEW.approved_by IS DISTINCT FROM OLD.approved_by
                   OR NEW.approved_at IS DISTINCT FROM OLD.approved_at
                   OR NEW.recall_reason IS DISTINCT FROM OLD.recall_reason THEN
                    RAISE EXCEPTION 'Rejected technical review cannot create approval evidence';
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
                   OR NEW.approved_at IS NOT NULL
                   OR NEW.recall_reason IS DISTINCT FROM OLD.recall_reason THEN
                    RAISE EXCEPTION 'Technical review acceptance requires an independent reviewer and timestamp';
                END IF;
                RETURN NEW;
            END IF;
            IF OLD.status = 'technically_reviewed' AND NEW.status = 'approved' THEN
                IF NEW.technical_reviewed_by IS DISTINCT FROM OLD.technical_reviewed_by
                   OR NEW.technical_reviewed_at IS DISTINCT FROM OLD.technical_reviewed_at
                   OR NEW.approved_by IS NULL
                   OR NEW.approved_by IN (NEW.created_by, NEW.technical_reviewed_by)
                   OR NEW.approved_at IS NULL
                   OR NEW.recall_reason IS DISTINCT FROM OLD.recall_reason THEN
                    RAISE EXCEPTION 'Report approval requires a distinct independent approver and timestamp';
                END IF;
                RETURN NEW;
            END IF;
            IF OLD.status = 'approved' AND NEW.status = 'superseded' THEN
                IF NEW.technical_reviewed_by IS DISTINCT FROM OLD.technical_reviewed_by
                   OR NEW.technical_reviewed_at IS DISTINCT FROM OLD.technical_reviewed_at
                   OR NEW.approved_by IS DISTINCT FROM OLD.approved_by
                   OR NEW.approved_at IS DISTINCT FROM OLD.approved_at
                   OR NEW.recall_reason IS DISTINCT FROM OLD.recall_reason THEN
                    RAISE EXCEPTION 'Superseding a report cannot alter its approval evidence';
                END IF;
                RETURN NEW;
            END IF;
            IF OLD.status IN ('approved', 'superseded') AND NEW.status = 'recalled' THEN
                IF NEW.technical_reviewed_by IS DISTINCT FROM OLD.technical_reviewed_by
                   OR NEW.technical_reviewed_at IS DISTINCT FROM OLD.technical_reviewed_at
                   OR NEW.approved_by IS DISTINCT FROM OLD.approved_by
                   OR NEW.approved_at IS DISTINCT FROM OLD.approved_at
                   OR NEW.recall_reason IS NULL
                   OR length(btrim(NEW.recall_reason)) < 10
                   OR NOT EXISTS (
                        SELECT 1 FROM laboratory_optocoupler_report_deliveries
                         WHERE report_id = OLD.id
                   ) THEN
                    RAISE EXCEPTION 'Report recall requires a specific reason and must preserve review and approval evidence';
                END IF;
                RETURN NEW;
            END IF;
            RAISE EXCEPTION 'Laboratory optocoupler report lifecycle transition is not permitted';
        END;
        $$;
    """)
