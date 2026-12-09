"""Allow only the initial NC association on otherwise immutable package inspections."""

from alembic import op

revision = "0181_package_inspection_nc_link_guard"
down_revision = "0180_reliability_observation_insert_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_ic_package_inspections_immutable ON ic_package_inspections")
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_ic_package_inspection_nc_link()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'IC package inspection evidence cannot be deleted';
            END IF;

            IF OLD.nonconformity_id IS NULL
               AND NEW.nonconformity_id IS NOT NULL
               AND (to_jsonb(OLD) - 'nonconformity_id')
                   IS NOT DISTINCT FROM (to_jsonb(NEW) - 'nonconformity_id')
               AND EXISTS (
                    SELECT 1
                      FROM nonconformities
                     WHERE id = NEW.nonconformity_id
                       AND source = 'ic_package_inspection'
                       AND created_by = NEW.inspected_by
               ) THEN
                RETURN NEW;
            END IF;

            RAISE EXCEPTION 'IC package inspection evidence is append-only; only its initial matching nonconformity link may be added';
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_ic_package_inspection_nc_link_guard
        BEFORE UPDATE OR DELETE ON ic_package_inspections
        FOR EACH ROW
        EXECUTE FUNCTION guard_ic_package_inspection_nc_link()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_ic_package_inspection_nc_link_guard ON ic_package_inspections")
    op.execute("DROP FUNCTION IF EXISTS guard_ic_package_inspection_nc_link()")
    op.execute("""
        CREATE TRIGGER trg_ic_package_inspections_immutable
        BEFORE UPDATE OR DELETE ON ic_package_inspections
        FOR EACH ROW
        EXECUTE FUNCTION reject_ic_semiconductor_evidence_mutation()
    """)
