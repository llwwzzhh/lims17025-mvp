"""Protect controlled package inspection profile content and approval lifecycle."""

from alembic import op

revision = "0178_package_profile_database_guard"
down_revision = "0177_ic_failure_analysis_case_database_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_ic_package_inspection_profile_lifecycle()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Package inspection profile revision history cannot be deleted';
            END IF;

            IF ROW(
                NEW.profile_code, NEW.revision, NEW.package_type,
                NEW.inspection_items, NEW.change_reason, NEW.created_by, NEW.created_at
            ) IS DISTINCT FROM ROW(
                OLD.profile_code, OLD.revision, OLD.package_type,
                OLD.inspection_items, OLD.change_reason, OLD.created_by, OLD.created_at
            ) THEN
                RAISE EXCEPTION 'Package inspection profile controlled content is immutable; create a new revision';
            END IF;

            IF OLD.status = 'draft' AND NEW.status = 'active' THEN
                IF OLD.approved_by IS NOT NULL OR OLD.approved_at IS NOT NULL
                   OR NEW.approved_by IS NULL
                   OR NEW.approved_by = NEW.created_by
                   OR NEW.approved_at IS NULL THEN
                    RAISE EXCEPTION 'Package profile activation requires a single independent approval and timestamp';
                END IF;
                RETURN NEW;
            END IF;

            IF OLD.status = 'active' AND NEW.status = 'superseded' THEN
                IF NEW.approved_by IS DISTINCT FROM OLD.approved_by
                   OR NEW.approved_at IS DISTINCT FROM OLD.approved_at
                   OR NEW.approved_by IS NULL OR NEW.approved_at IS NULL THEN
                    RAISE EXCEPTION 'Superseding an active package profile cannot alter its approval evidence';
                END IF;
                RETURN NEW;
            END IF;

            RAISE EXCEPTION 'Package inspection profile lifecycle permits only draft -> active -> superseded';
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_ic_package_inspection_profile_lifecycle_guard
        BEFORE UPDATE OR DELETE ON ic_package_inspection_profiles
        FOR EACH ROW
        EXECUTE FUNCTION guard_ic_package_inspection_profile_lifecycle()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_ic_package_inspection_profile_lifecycle_guard ON ic_package_inspection_profiles")
    op.execute("DROP FUNCTION IF EXISTS guard_ic_package_inspection_profile_lifecycle()")
