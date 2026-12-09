"""Require failed IC reliability observations to commit with their exact NC and lot hold."""

from alembic import op

revision = "0206_ic_reliability_observation_nc_deferred_guard"
down_revision = "0205_ic_electrical_measurement_insert_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION verify_ic_reliability_observation_nonconformity()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            observation_row RECORD;
            study_row RECORD;
            nc_row RECORD;
            lot_row RECORD;
        BEGIN
            SELECT id, study_id, unit_identifier, result, recorded_by
              INTO observation_row
              FROM ic_reliability_observations
             WHERE id = NEW.id;

            IF NOT FOUND THEN
                RETURN NULL;
            END IF;

            SELECT id, lot_id
              INTO study_row
              FROM ic_reliability_studies
             WHERE id = observation_row.study_id;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'IC reliability observation study does not exist';
            END IF;

            SELECT id, source, reliability_observation_id, created_by
              INTO nc_row
              FROM nonconformities
             WHERE reliability_observation_id = observation_row.id
             FOR UPDATE;

            IF observation_row.result = 'fail' THEN
                IF NOT FOUND THEN
                    RAISE EXCEPTION 'Failed IC reliability observation must commit with its linked nonconformity';
                END IF;

                IF nc_row.source <> 'ic_reliability_observation'
                   OR nc_row.reliability_observation_id <> observation_row.id
                   OR nc_row.created_by <> observation_row.recorded_by THEN
                    RAISE EXCEPTION 'IC reliability observation nonconformity must preserve exact source and executor provenance';
                END IF;

                SELECT id, status, hold_nc_id
                  INTO lot_row
                  FROM ic_lots
                 WHERE id = study_row.lot_id;

                IF NOT FOUND THEN
                    RAISE EXCEPTION 'IC reliability observation lot does not exist';
                END IF;

                IF lot_row.status <> 'hold'
                   OR lot_row.hold_nc_id <> nc_row.id THEN
                    RAISE EXCEPTION 'Failed IC reliability observation must commit with its exact lot quality hold';
                END IF;
            ELSIF FOUND THEN
                RAISE EXCEPTION 'A passing IC reliability observation cannot be linked to a failure nonconformity';
            END IF;

            RETURN NULL;
        END;
        $$;
    """)
    op.execute("""
        CREATE CONSTRAINT TRIGGER trg_ic_reliability_observation_nc_deferred_guard
        AFTER INSERT ON ic_reliability_observations
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW
        EXECUTE FUNCTION verify_ic_reliability_observation_nonconformity()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_ic_reliability_observation_nc_deferred_guard ON ic_reliability_observations")
    op.execute("DROP FUNCTION IF EXISTS verify_ic_reliability_observation_nonconformity()")
