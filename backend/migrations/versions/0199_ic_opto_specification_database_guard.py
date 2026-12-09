"""Protect approved IC optocoupler specifications and their controlled revision lifecycle."""

from alembic import op
import sqlalchemy as sa

revision = "0199_ic_opto_specification_database_guard"
down_revision = "0198_ic_opto_report_source_lineage_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    duplicate_approvals = op.get_bind().execute(sa.text("""
        SELECT EXISTS (
            SELECT 1
              FROM ic_optocoupler_specifications
             WHERE status = 'approved'
             GROUP BY product_id
            HAVING COUNT(*) > 1
        )
    """)).scalar()
    if duplicate_approvals:
        raise RuntimeError("IC optocoupler product has multiple simultaneously approved specifications")

    op.create_index(
        "uq_ic_opto_spec_single_approved",
        "ic_optocoupler_specifications",
        ["product_id"],
        unique=True,
        postgresql_where=sa.text("status = 'approved'"),
    )

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_ic_optocoupler_specification_insert()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            required_count BIGINT;
            distinct_required_count BIGINT;
        BEGIN
            IF NEW.status <> 'draft'
               OR NEW.approved_by IS NOT NULL OR NEW.approved_at IS NOT NULL
               OR NEW.created_by IS NULL OR NEW.created_at IS NULL
               OR NULLIF(BTRIM(NEW.specification_revision), '') IS NULL
               OR NEW.required_sample_quantity < 1
               OR jsonb_typeof(NEW.acceptance_limits::jsonb) <> 'object'
               OR NEW.acceptance_limits::jsonb = '{}'::jsonb
               OR jsonb_typeof(NEW.required_test_parameters::jsonb) <> 'array'
               OR jsonb_array_length(NEW.required_test_parameters::jsonb) < 1 THEN
                RAISE EXCEPTION 'IC optocoupler specification must begin as a complete draft sampling and acceptance plan';
            END IF;

            SELECT count(*), count(DISTINCT upper(btrim(value)))
              INTO required_count, distinct_required_count
              FROM jsonb_array_elements_text(NEW.required_test_parameters::jsonb) AS parameters(value);

            IF required_count <> distinct_required_count
               OR EXISTS (
                    SELECT 1
                      FROM jsonb_array_elements_text(NEW.required_test_parameters::jsonb) AS parameters(value)
                     WHERE NULLIF(BTRIM(value), '') IS NULL
                        OR NOT (NEW.acceptance_limits::jsonb ? upper(btrim(value)))
               ) THEN
                RAISE EXCEPTION 'Every required IC test parameter must be unique and have an explicit acceptance limit';
            END IF;

            IF EXISTS (
                SELECT 1
                  FROM jsonb_each(NEW.acceptance_limits::jsonb) AS limits(parameter_code, limit_data)
                 WHERE NULLIF(BTRIM(parameter_code), '') IS NULL
                    OR parameter_code <> upper(btrim(parameter_code))
                    OR jsonb_typeof(limit_data) <> 'object'
                    OR NULLIF(BTRIM(limit_data->>'unit'), '') IS NULL
                    OR (limit_data->>'lower') IS NULL AND (limit_data->>'upper') IS NULL
                    OR ((limit_data->>'lower') IS NOT NULL
                        AND jsonb_typeof(limit_data->'lower') <> 'number')
                    OR ((limit_data->>'upper') IS NOT NULL
                        AND jsonb_typeof(limit_data->'upper') <> 'number')
                    OR ((limit_data->>'lower') IS NOT NULL
                        AND NOT ((limit_data->>'lower')::double precision > '-Infinity'::double precision
                                 AND (limit_data->>'lower')::double precision < 'Infinity'::double precision))
                    OR ((limit_data->>'upper') IS NOT NULL
                        AND NOT ((limit_data->>'upper')::double precision > '-Infinity'::double precision
                                 AND (limit_data->>'upper')::double precision < 'Infinity'::double precision))
                    OR ((limit_data->>'lower') IS NOT NULL
                        AND (limit_data->>'upper') IS NOT NULL
                        AND (limit_data->>'lower')::numeric > (limit_data->>'upper')::numeric)
            ) THEN
                RAISE EXCEPTION 'IC optocoupler acceptance limits require valid units and finite ordered numeric bounds';
            END IF;

            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_ic_opto_specification_insert_guard
        BEFORE INSERT ON ic_optocoupler_specifications
        FOR EACH ROW
        EXECUTE FUNCTION guard_ic_optocoupler_specification_insert()
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_ic_optocoupler_specification_lifecycle()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'IC optocoupler specification revision history cannot be deleted';
            END IF;

            IF (to_jsonb(OLD) - ARRAY['status', 'approved_by', 'approved_at'])
               IS DISTINCT FROM
               (to_jsonb(NEW) - ARRAY['status', 'approved_by', 'approved_at']) THEN
                RAISE EXCEPTION 'IC optocoupler specification content and identity are immutable; create a new revision';
            END IF;

            IF OLD.status = 'draft' AND NEW.status = 'approved' THEN
                IF OLD.approved_by IS NOT NULL OR OLD.approved_at IS NOT NULL
                   OR NEW.approved_by IS NULL
                   OR NEW.approved_by = NEW.created_by
                   OR NEW.approved_at IS NULL THEN
                    RAISE EXCEPTION 'IC optocoupler specification approval requires an independent approver and timestamp';
                END IF;
                RETURN NEW;
            END IF;

            IF OLD.status = 'approved' AND NEW.status = 'superseded' THEN
                IF NEW.approved_by IS DISTINCT FROM OLD.approved_by
                   OR NEW.approved_at IS DISTINCT FROM OLD.approved_at
                   OR NEW.approved_by IS NULL OR NEW.approved_at IS NULL THEN
                    RAISE EXCEPTION 'Superseding an approved IC optocoupler specification cannot alter its approval evidence';
                END IF;
                RETURN NEW;
            END IF;

            RAISE EXCEPTION 'IC optocoupler specification lifecycle permits only draft -> approved -> superseded';
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_ic_opto_specification_lifecycle_guard
        BEFORE UPDATE OR DELETE ON ic_optocoupler_specifications
        FOR EACH ROW
        EXECUTE FUNCTION guard_ic_optocoupler_specification_lifecycle()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_ic_opto_specification_lifecycle_guard ON ic_optocoupler_specifications")
    op.execute("DROP FUNCTION IF EXISTS guard_ic_optocoupler_specification_lifecycle()")
    op.execute("DROP TRIGGER IF EXISTS trg_ic_opto_specification_insert_guard ON ic_optocoupler_specifications")
    op.execute("DROP FUNCTION IF EXISTS guard_ic_optocoupler_specification_insert()")
    op.drop_index("uq_ic_opto_spec_single_approved", table_name="ic_optocoupler_specifications")
