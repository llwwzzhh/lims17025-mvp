"""Add immutable formal NC/CAPA traceability links for KPI measurements."""

from alembic import op

revision = "0215_quality_objective_nonconformity_link"
down_revision = "0214_personnel_competence_insert_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE quality_objective_nonconformity_links (
            id SERIAL PRIMARY KEY,
            measurement_id INTEGER NOT NULL REFERENCES quality_objective_measurements(id) ON DELETE RESTRICT,
            nonconformity_id INTEGER NOT NULL REFERENCES nonconformities(id) ON DELETE RESTRICT,
            linked_by INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            linked_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            rationale TEXT NOT NULL,
            CONSTRAINT uq_quality_objective_measurement_nc UNIQUE (measurement_id, nonconformity_id)
        )
    """)
    op.execute("CREATE INDEX ix_quality_objective_nc_link_measurement ON quality_objective_nonconformity_links(measurement_id)")
    op.execute("CREATE INDEX ix_quality_objective_nc_link_nonconformity ON quality_objective_nonconformity_links(nonconformity_id)")
    op.execute("""
        CREATE FUNCTION validate_quality_objective_nonconformity_link()
        RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE measurement_row record;
        DECLARE actor_active boolean;
        BEGIN
            IF NEW.measurement_id IS NULL OR NEW.measurement_id <= 0
               OR NEW.nonconformity_id IS NULL OR NEW.nonconformity_id <= 0
               OR NEW.linked_by IS NULL OR NEW.linked_by <= 0 THEN
                RAISE EXCEPTION 'KPI nonconformity link requires positive identifiers';
            END IF;
            IF NEW.rationale IS NULL OR length(trim(NEW.rationale)) < 20 THEN
                RAISE EXCEPTION 'KPI nonconformity link requires substantive rationale';
            END IF;
            IF NEW.linked_at IS NULL OR NEW.linked_at > now() THEN
                RAISE EXCEPTION 'KPI nonconformity link timestamp is invalid';
            END IF;
            SELECT snapshot, corrective_action_required
            INTO measurement_row
            FROM quality_objective_measurements
            WHERE id = NEW.measurement_id
            FOR UPDATE;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'KPI measurement does not exist for the requested NC link';
            END IF;
            IF NOT (
                measurement_row.corrective_action_required = true
                OR measurement_row.snapshot->>'target_met' = 'false'
            ) THEN
                RAISE EXCEPTION 'Only missed-target or corrective-action-required KPI measurements may link to an NC';
            END IF;
            SELECT is_active INTO actor_active FROM users WHERE id = NEW.linked_by FOR UPDATE;
            IF COALESCE(actor_active, false) = false THEN
                RAISE EXCEPTION 'KPI nonconformity link requires an active linking user';
            END IF;
            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_quality_objective_nonconformity_link_insert_guard
        BEFORE INSERT ON quality_objective_nonconformity_links
        FOR EACH ROW EXECUTE FUNCTION validate_quality_objective_nonconformity_link();
    """)
    op.execute("""
        CREATE FUNCTION prevent_quality_objective_nonconformity_link_mutation()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'KPI nonconformity links are append-only';
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_quality_objective_nonconformity_link_immutable
        BEFORE UPDATE OR DELETE ON quality_objective_nonconformity_links
        FOR EACH ROW EXECUTE FUNCTION prevent_quality_objective_nonconformity_link_mutation();
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_quality_objective_nonconformity_link_immutable ON quality_objective_nonconformity_links")
    op.execute("DROP FUNCTION IF EXISTS prevent_quality_objective_nonconformity_link_mutation()")
    op.execute("DROP TRIGGER IF EXISTS trg_quality_objective_nonconformity_link_insert_guard ON quality_objective_nonconformity_links")
    op.execute("DROP FUNCTION IF EXISTS validate_quality_objective_nonconformity_link()")
    op.execute("DROP TABLE IF EXISTS quality_objective_nonconformity_links")
