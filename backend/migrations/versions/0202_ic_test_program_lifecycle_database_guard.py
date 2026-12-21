"""Protect semiconductor IC test program revisions and independently attributed activation."""

from alembic import op
import sqlalchemy as sa

revision = "0202_ic_test_program_lifecycle_database_guard"
down_revision = "0201_ic_lot_quality_lifecycle_database_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("ic_test_programs", sa.Column("activated_by", sa.Integer(), nullable=True))
    op.add_column("ic_test_programs", sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True))
    op.create_foreign_key(
        "fk_ic_test_program_activated_by",
        "ic_test_programs",
        "users",
        ["activated_by"],
        ["id"],
        ondelete="RESTRICT",
    )

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_ic_test_program_insert()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            method_row RECORD;
            version_row RECORD;
        BEGIN
            IF NEW.status <> 'draft'
               OR NEW.activated_by IS NOT NULL OR NEW.activated_at IS NOT NULL
               OR NEW.created_by IS NULL OR NEW.created_at IS NULL
               OR NULLIF(BTRIM(NEW.program_code), '') IS NULL
               OR NULLIF(BTRIM(NEW.revision), '') IS NULL
               OR NEW.test_stage NOT IN (
                   'wafer_sort', 'final_test', 'system_level', 'reliability',
                   'characterization', 'electrical', 'package', 'other'
               )
               OR jsonb_typeof(NEW.test_conditions::jsonb) <> 'object'
               OR jsonb_typeof(NEW.test_limits::jsonb) <> 'object'
               OR NEW.test_limits::jsonb = '{}'::jsonb THEN
                RAISE EXCEPTION 'IC test program must be created as a complete draft revision with explicit test limits';
            END IF;

            IF NOT EXISTS (SELECT 1 FROM ic_products WHERE id = NEW.product_id) THEN
                RAISE EXCEPTION 'IC test program product does not exist';
            END IF;

            SELECT id, status, current_version
              INTO method_row
              FROM controlled_documents
             WHERE id = NEW.method_document_id
             FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'IC test program controlled method does not exist';
            END IF;

            IF method_row.status <> 'active' OR method_row.current_version <> NEW.method_version THEN
                RAISE EXCEPTION 'IC test program must reference the exact current active controlled method';
            END IF;

            SELECT id, status, created_by, approved_by, approved_at
              INTO version_row
              FROM document_versions
             WHERE document_id = NEW.method_document_id
               AND version = NEW.method_version
             FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'IC test program controlled method version does not exist';
            END IF;

            IF version_row.status <> 'approved'
               OR version_row.approved_by IS NULL OR version_row.approved_at IS NULL
               OR version_row.approved_by = version_row.created_by THEN
                RAISE EXCEPTION 'IC test program requires an independently approved controlled method version';
            END IF;

            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_ic_test_program_insert_guard
        BEFORE INSERT ON ic_test_programs
        FOR EACH ROW
        EXECUTE FUNCTION guard_ic_test_program_insert()
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_ic_test_program_lifecycle()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            method_row RECORD;
            version_row RECORD;
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'IC test program revision history cannot be deleted';
            END IF;

            IF (to_jsonb(OLD) - ARRAY['status', 'activated_by', 'activated_at'])
               IS DISTINCT FROM
               (to_jsonb(NEW) - ARRAY['status', 'activated_by', 'activated_at']) THEN
                RAISE EXCEPTION 'IC test program identity, method revision, conditions and limits are immutable; create a new revision';
            END IF;

            IF OLD.status = 'draft' AND NEW.status = 'active' THEN
                IF OLD.activated_by IS NOT NULL OR OLD.activated_at IS NOT NULL
                   OR NEW.activated_by IS NULL OR NEW.activated_at IS NULL
                   OR NEW.activated_by = NEW.created_by THEN
                    RAISE EXCEPTION 'IC test program activation requires an independent actor and timestamp';
                END IF;

                SELECT id, status, current_version
                  INTO method_row
                  FROM controlled_documents
                 WHERE id = NEW.method_document_id
                 FOR UPDATE;

                IF NOT FOUND THEN
                    RAISE EXCEPTION 'IC test program controlled method no longer exists';
                END IF;

                IF method_row.status <> 'active' OR method_row.current_version <> NEW.method_version THEN
                    RAISE EXCEPTION 'IC test program cannot activate against an obsolete or inactive method version';
                END IF;

                SELECT id, status, created_by, approved_by, approved_at
                  INTO version_row
                  FROM document_versions
                 WHERE document_id = NEW.method_document_id
                   AND version = NEW.method_version
                 FOR UPDATE;

                IF NOT FOUND THEN
                    RAISE EXCEPTION 'IC test program controlled method version no longer exists';
                END IF;

                IF version_row.status <> 'approved'
                   OR version_row.approved_by IS NULL OR version_row.approved_at IS NULL
                   OR version_row.approved_by = version_row.created_by
                   OR version_row.approved_by = NEW.activated_by THEN
                    RAISE EXCEPTION 'IC test program activation requires an independently approved method version and a separate activation authority';
                END IF;

                RETURN NEW;
            END IF;

            RAISE EXCEPTION 'IC test program lifecycle permits only draft -> active; create a new revision for changes';
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_ic_test_program_lifecycle_guard
        BEFORE UPDATE OR DELETE ON ic_test_programs
        FOR EACH ROW
        EXECUTE FUNCTION guard_ic_test_program_lifecycle()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_ic_test_program_lifecycle_guard ON ic_test_programs")
    op.execute("DROP FUNCTION IF EXISTS guard_ic_test_program_lifecycle()")
    op.execute("DROP TRIGGER IF EXISTS trg_ic_test_program_insert_guard ON ic_test_programs")
    op.execute("DROP FUNCTION IF EXISTS guard_ic_test_program_insert()")
    op.drop_constraint("fk_ic_test_program_activated_by", "ic_test_programs", type_="foreignkey")
    op.drop_column("ic_test_programs", "activated_at")
    op.drop_column("ic_test_programs", "activated_by")
