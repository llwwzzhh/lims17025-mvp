"""Require independent approval before newly created quality objectives become active.

Existing active objectives are retained as legacy records; their historical approval
cannot be reconstructed and is deliberately not fabricated.
"""
from alembic import op
import sqlalchemy as sa

revision = "0234_quality_objective_approval_lifecycle"
down_revision = "0233_quality_objective_measurement_period_unique"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "quality_objectives",
        sa.Column("approved_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True),
    )
    op.add_column(
        "quality_objectives",
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_check_constraint(
        "ck_quality_objective_approval_provenance_pair",
        "quality_objectives",
        "(approved_by IS NULL AND approved_at IS NULL) OR "
        "(approved_by IS NOT NULL AND approved_at IS NOT NULL)",
    )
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
    op.execute("""
        CREATE TRIGGER trg_quality_objective_approval_lifecycle
        BEFORE INSERT OR UPDATE OR DELETE ON quality_objectives
        FOR EACH ROW EXECUTE FUNCTION guard_quality_objective_approval_lifecycle();
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_quality_objective_approval_lifecycle ON quality_objectives")
    op.execute("DROP FUNCTION IF EXISTS guard_quality_objective_approval_lifecycle()")
    op.drop_constraint("ck_quality_objective_approval_provenance_pair", "quality_objectives", type_="check")
    op.drop_column("quality_objectives", "approved_at")
    op.drop_column("quality_objectives", "approved_by")
