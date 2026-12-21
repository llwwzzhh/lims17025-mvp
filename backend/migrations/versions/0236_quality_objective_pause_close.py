"""Add controlled pause and close transitions for approved quality objectives."""

from alembic import op

revision = "0236_quality_objective_pause_close"
down_revision = "0235_quality_objective_active_user_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_quality_objective_approval_lifecycle()
        RETURNS trigger AS $$
        BEGIN
            IF TG_OP = 'INSERT' THEN
                IF NEW.status <> 'draft'
                   OR NEW.approved_by IS NOT NULL
                   OR NEW.approved_at IS NOT NULL THEN
                    RAISE EXCEPTION 'New quality objectives must start in draft without approval provenance';
                END IF;
                RETURN NEW;
            END IF;
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Quality objective definitions cannot be deleted';
            END IF;

            IF OLD.status = 'draft'
               AND NEW.status = 'active'
               AND NEW.approved_by IS NOT NULL
               AND NEW.approved_at IS NOT NULL
               AND NEW.approved_at <= CURRENT_TIMESTAMP
               AND NEW.approved_by <> NEW.created_by
               AND NEW.id = OLD.id
               AND NEW.objective_code = OLD.objective_code
               AND NEW.title = OLD.title
               AND NEW.description = OLD.description
               AND NEW.metric_name = OLD.metric_name
               AND NEW.unit = OLD.unit
               AND NEW.target_operator = OLD.target_operator
               AND NEW.target_value = OLD.target_value
               AND NEW.measurement_frequency = OLD.measurement_frequency
               AND NEW.data_source = OLD.data_source
               AND NEW.owner_id = OLD.owner_id
               AND NEW.period_start = OLD.period_start
               AND NEW.period_end = OLD.period_end
               AND NEW.created_by = OLD.created_by
               AND NEW.created_at = OLD.created_at
               AND OLD.approved_by IS NULL
               AND OLD.approved_at IS NULL THEN
                RETURN NEW;
            END IF;

            IF (
                (OLD.status = 'active' AND NEW.status IN ('paused', 'closed'))
                OR (OLD.status = 'paused' AND NEW.status = 'closed')
            )
               AND NEW.approved_by IS NOT DISTINCT FROM OLD.approved_by
               AND NEW.approved_at IS NOT DISTINCT FROM OLD.approved_at
               AND NEW.id = OLD.id
               AND NEW.objective_code = OLD.objective_code
               AND NEW.title = OLD.title
               AND NEW.description = OLD.description
               AND NEW.metric_name = OLD.metric_name
               AND NEW.unit = OLD.unit
               AND NEW.target_operator = OLD.target_operator
               AND NEW.target_value = OLD.target_value
               AND NEW.measurement_frequency = OLD.measurement_frequency
               AND NEW.data_source = OLD.data_source
               AND NEW.owner_id = OLD.owner_id
               AND NEW.period_start = OLD.period_start
               AND NEW.period_end = OLD.period_end
               AND NEW.created_by = OLD.created_by
               AND NEW.created_at = OLD.created_at THEN
                RETURN NEW;
            END IF;

            RAISE EXCEPTION 'Quality objective permits approval, controlled pause, or controlled closure only';
        END;
        $$ LANGUAGE plpgsql;
    """)


def downgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_quality_objective_approval_lifecycle()
        RETURNS trigger AS $$
        BEGIN
            IF TG_OP = 'INSERT' THEN
                IF NEW.status <> 'draft'
                   OR NEW.approved_by IS NOT NULL
                   OR NEW.approved_at IS NOT NULL THEN
                    RAISE EXCEPTION 'New quality objectives must start in draft without approval provenance';
                END IF;
                RETURN NEW;
            END IF;
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Quality objective definitions cannot be deleted';
            END IF;
            IF OLD.status = 'draft'
               AND NEW.status = 'active'
               AND NEW.approved_by IS NOT NULL
               AND NEW.approved_at IS NOT NULL
               AND NEW.approved_at <= CURRENT_TIMESTAMP
               AND NEW.approved_by <> NEW.created_by
               AND NEW.id = OLD.id
               AND NEW.objective_code = OLD.objective_code
               AND NEW.title = OLD.title
               AND NEW.description = OLD.description
               AND NEW.metric_name = OLD.metric_name
               AND NEW.unit = OLD.unit
               AND NEW.target_operator = OLD.target_operator
               AND NEW.target_value = OLD.target_value
               AND NEW.measurement_frequency = OLD.measurement_frequency
               AND NEW.data_source = OLD.data_source
               AND NEW.owner_id = OLD.owner_id
               AND NEW.period_start = OLD.period_start
               AND NEW.period_end = OLD.period_end
               AND NEW.created_by = OLD.created_by
               AND NEW.created_at = OLD.created_at
               AND OLD.approved_by IS NULL
               AND OLD.approved_at IS NULL THEN
                RETURN NEW;
            END IF;
            RAISE EXCEPTION 'Quality objective permits only one independent draft-to-active approval transition';
        END;
        $$ LANGUAGE plpgsql;
    """)
