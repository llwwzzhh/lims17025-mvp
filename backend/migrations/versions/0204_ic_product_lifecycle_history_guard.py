"""Add controlled lifecycle history for semiconductor IC product master records."""

from alembic import op
import sqlalchemy as sa

revision = "0204_ic_product_lifecycle_history_guard"
down_revision = "0203_ic_test_run_result_integrity_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("ic_products", sa.Column("lifecycle_changed_by", sa.Integer(), nullable=True))
    op.add_column("ic_products", sa.Column("lifecycle_changed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("ic_products", sa.Column("lifecycle_change_reason", sa.Text(), nullable=True))
    op.create_foreign_key(
        "fk_ic_product_lifecycle_changed_by",
        "ic_products",
        "users",
        ["lifecycle_changed_by"],
        ["id"],
        ondelete="RESTRICT",
    )

    op.create_table(
        "ic_product_lifecycle_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("product_id", sa.Integer(), sa.ForeignKey("ic_products.id", ondelete="RESTRICT"), nullable=False, index=True),
        sa.Column("previous_status", sa.String(length=30), nullable=False),
        sa.Column("new_status", sa.String(length=30), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("actor_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("previous_status <> new_status", name="ck_ic_product_lifecycle_status_changed"),
        sa.UniqueConstraint("product_id", "previous_status", "new_status", name="uq_ic_product_lifecycle_transition"),
    )

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_ic_product_insert()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF NEW.lifecycle_status <> 'development'
               OR NEW.lifecycle_changed_by IS NOT NULL
               OR NEW.lifecycle_changed_at IS NOT NULL
               OR NEW.lifecycle_change_reason IS NOT NULL
               OR NULLIF(BTRIM(NEW.product_code), '') IS NULL
               OR NULLIF(BTRIM(NEW.product_name), '') IS NULL
               OR NULLIF(BTRIM(NEW.device_family), '') IS NULL
               OR NEW.created_by IS NULL OR NEW.created_at IS NULL
               OR (NEW.wafer_size_mm IS NOT NULL AND NEW.wafer_size_mm <= 0) THEN
                RAISE EXCEPTION 'IC product must be created as a complete development-stage master record';
            END IF;
            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_ic_product_insert_guard
        BEFORE INSERT ON ic_products
        FOR EACH ROW
        EXECUTE FUNCTION guard_ic_product_insert()
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_ic_product_lifecycle()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF (to_jsonb(OLD) - ARRAY[
                    'lifecycle_status', 'lifecycle_changed_by',
                    'lifecycle_changed_at', 'lifecycle_change_reason'
                ])
               IS DISTINCT FROM
               (to_jsonb(NEW) - ARRAY[
                    'lifecycle_status', 'lifecycle_changed_by',
                    'lifecycle_changed_at', 'lifecycle_change_reason'
                ]) THEN
                RAISE EXCEPTION 'IC product identity and technical master data are immutable; create a controlled new product identity';
            END IF;

            IF NEW.lifecycle_status = OLD.lifecycle_status THEN
                IF NEW.lifecycle_changed_by IS DISTINCT FROM OLD.lifecycle_changed_by
                   OR NEW.lifecycle_changed_at IS DISTINCT FROM OLD.lifecycle_changed_at
                   OR NEW.lifecycle_change_reason IS DISTINCT FROM OLD.lifecycle_change_reason THEN
                    RAISE EXCEPTION 'IC product lifecycle evidence can change only with a valid lifecycle transition';
                END IF;
                RETURN NEW;
            END IF;

            IF NOT (
                (OLD.lifecycle_status = 'development' AND NEW.lifecycle_status IN ('qualification', 'obsolete'))
                OR (OLD.lifecycle_status = 'qualification' AND NEW.lifecycle_status IN ('production', 'obsolete'))
                OR (OLD.lifecycle_status = 'production' AND NEW.lifecycle_status = 'obsolete')
            ) THEN
                RAISE EXCEPTION 'IC product lifecycle permits only development -> qualification -> production -> obsolete';
            END IF;

            IF NEW.lifecycle_changed_by IS NULL
               OR NEW.lifecycle_changed_at IS NULL
               OR NULLIF(BTRIM(NEW.lifecycle_change_reason), '') IS NULL
               OR length(btrim(NEW.lifecycle_change_reason)) < 10
               OR NEW.lifecycle_changed_by = NEW.created_by THEN
                RAISE EXCEPTION 'IC product lifecycle transition requires a meaningful reason and independent actor attribution';
            END IF;

            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_ic_product_lifecycle_guard
        BEFORE UPDATE ON ic_products
        FOR EACH ROW
        EXECUTE FUNCTION guard_ic_product_lifecycle()
    """)
    op.execute("""
        CREATE OR REPLACE FUNCTION prevent_ic_product_delete()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION 'IC product master records cannot be deleted; mark the product obsolete';
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_ic_product_no_delete
        BEFORE DELETE ON ic_products
        FOR EACH ROW
        EXECUTE FUNCTION prevent_ic_product_delete()
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_ic_product_lifecycle_event_insert()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            product_row RECORD;
        BEGIN
            SELECT id, lifecycle_status, lifecycle_changed_by,
                   lifecycle_changed_at, lifecycle_change_reason
              INTO product_row
              FROM ic_products
             WHERE id = NEW.product_id
             FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'IC product lifecycle event product does not exist';
            END IF;

            IF product_row.lifecycle_status <> NEW.new_status
               OR product_row.lifecycle_changed_by <> NEW.actor_user_id
               OR product_row.lifecycle_changed_at IS DISTINCT FROM NEW.created_at
               OR product_row.lifecycle_change_reason IS DISTINCT FROM NEW.reason
               OR NEW.previous_status = NEW.new_status
               OR NULLIF(BTRIM(NEW.reason), '') IS NULL
               OR length(btrim(NEW.reason)) < 10 THEN
                RAISE EXCEPTION 'IC product lifecycle event must match the exact attributed product status transition';
            END IF;

            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_ic_product_lifecycle_event_insert_guard
        BEFORE INSERT ON ic_product_lifecycle_events
        FOR EACH ROW
        EXECUTE FUNCTION guard_ic_product_lifecycle_event_insert()
    """)
    op.execute("""
        CREATE OR REPLACE FUNCTION prevent_ic_product_lifecycle_event_mutation()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION 'IC product lifecycle history is append-only';
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_ic_product_lifecycle_event_append_only
        BEFORE UPDATE OR DELETE ON ic_product_lifecycle_events
        FOR EACH ROW
        EXECUTE FUNCTION prevent_ic_product_lifecycle_event_mutation()
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION require_ic_product_lifecycle_event()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                  FROM ic_product_lifecycle_events event
                 WHERE event.product_id = NEW.id
                   AND event.previous_status = OLD.lifecycle_status
                   AND event.new_status = NEW.lifecycle_status
                   AND event.actor_user_id = NEW.lifecycle_changed_by
                   AND event.created_at = NEW.lifecycle_changed_at
                   AND event.reason = NEW.lifecycle_change_reason
            ) THEN
                RAISE EXCEPTION 'IC product lifecycle status transition requires a matching immutable history event';
            END IF;
            RETURN NULL;
        END;
        $$;
    """)
    op.execute("""
        CREATE CONSTRAINT TRIGGER trg_ic_product_lifecycle_event_required
        AFTER UPDATE ON ic_products
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW
        WHEN (OLD.lifecycle_status IS DISTINCT FROM NEW.lifecycle_status)
        EXECUTE FUNCTION require_ic_product_lifecycle_event()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_ic_product_lifecycle_event_required ON ic_products")
    op.execute("DROP FUNCTION IF EXISTS require_ic_product_lifecycle_event()")
    op.execute("DROP TRIGGER IF EXISTS trg_ic_product_lifecycle_event_append_only ON ic_product_lifecycle_events")
    op.execute("DROP FUNCTION IF EXISTS prevent_ic_product_lifecycle_event_mutation()")
    op.execute("DROP TRIGGER IF EXISTS trg_ic_product_lifecycle_event_insert_guard ON ic_product_lifecycle_events")
    op.execute("DROP FUNCTION IF EXISTS guard_ic_product_lifecycle_event_insert()")
    op.execute("DROP TRIGGER IF EXISTS trg_ic_product_no_delete ON ic_products")
    op.execute("DROP FUNCTION IF EXISTS prevent_ic_product_delete()")
    op.execute("DROP TRIGGER IF EXISTS trg_ic_product_lifecycle_guard ON ic_products")
    op.execute("DROP FUNCTION IF EXISTS guard_ic_product_lifecycle()")
    op.execute("DROP TRIGGER IF EXISTS trg_ic_product_insert_guard ON ic_products")
    op.execute("DROP FUNCTION IF EXISTS guard_ic_product_insert()")
    op.drop_table("ic_product_lifecycle_events")
    op.drop_constraint("fk_ic_product_lifecycle_changed_by", "ic_products", type_="foreignkey")
    op.drop_column("ic_products", "lifecycle_change_reason")
    op.drop_column("ic_products", "lifecycle_changed_at")
    op.drop_column("ic_products", "lifecycle_changed_by")
