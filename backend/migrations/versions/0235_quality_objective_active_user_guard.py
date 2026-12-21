"""Require active users for new quality objective ownership and approval provenance.

This guard applies prospectively and does not rewrite historical objective records.
"""
from alembic import op

revision = "0235_quality_objective_active_user_guard"
down_revision = "0234_quality_objective_approval_lifecycle"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE FUNCTION guard_quality_objective_active_users()
        RETURNS trigger AS $$
        BEGIN
            IF TG_OP = 'INSERT' OR NEW.owner_id IS DISTINCT FROM OLD.owner_id THEN
                IF NOT EXISTS (
                    SELECT 1 FROM users
                    WHERE id = NEW.owner_id AND is_active = TRUE
                ) THEN
                    RAISE EXCEPTION 'Quality objective owner must be an active user';
                END IF;
            END IF;
            IF TG_OP = 'INSERT' OR NEW.created_by IS DISTINCT FROM OLD.created_by THEN
                IF NOT EXISTS (
                    SELECT 1 FROM users
                    WHERE id = NEW.created_by AND is_active = TRUE
                ) THEN
                    RAISE EXCEPTION 'Quality objective creator must be an active user';
                END IF;
            END IF;
            IF NEW.approved_by IS NOT NULL
                AND (TG_OP = 'INSERT' OR NEW.approved_by IS DISTINCT FROM OLD.approved_by) THEN
                IF NOT EXISTS (
                    SELECT 1 FROM users
                    WHERE id = NEW.approved_by AND is_active = TRUE
                ) THEN
                    RAISE EXCEPTION 'Quality objective approver must be an active user';
                END IF;
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
    """)
    op.execute("""
        CREATE TRIGGER trg_quality_objective_active_users
        BEFORE INSERT OR UPDATE ON quality_objectives
        FOR EACH ROW EXECUTE FUNCTION guard_quality_objective_active_users();
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_quality_objective_active_users ON quality_objectives")
    op.execute("DROP FUNCTION IF EXISTS guard_quality_objective_active_users()")
