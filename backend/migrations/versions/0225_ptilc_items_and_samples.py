"""Add independently traceable PT/ILC items and samples."""
from alembic import op

revision = "0225_ptilc_items_and_samples"
down_revision = "0224_ptilc_assigned_value_unit"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
      CREATE TABLE proficiency_testing_items (
        id SERIAL PRIMARY KEY,
        program_id INTEGER NOT NULL REFERENCES proficiency_testing_programs(id) ON DELETE RESTRICT,
        item_code VARCHAR(80) NOT NULL,
        measurand VARCHAR(240) NOT NULL,
        method_reference VARCHAR(240) NOT NULL,
        result_type VARCHAR(16) NOT NULL DEFAULT 'numeric',
        result_unit VARCHAR(80),
        evaluation_criteria JSONB NOT NULL,
        created_by INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        CONSTRAINT ck_ptilc_item_code CHECK (length(trim(item_code)) BETWEEN 1 AND 80),
        CONSTRAINT ck_ptilc_item_measurand CHECK (length(trim(measurand)) BETWEEN 2 AND 240),
        CONSTRAINT ck_ptilc_item_method CHECK (length(trim(method_reference)) BETWEEN 2 AND 240),
        CONSTRAINT ck_ptilc_item_result_type CHECK (result_type IN ('numeric','qualitative')),
        CONSTRAINT ck_ptilc_item_result_mode CHECK (
          (result_type='numeric' AND result_unit IS NOT NULL AND length(trim(result_unit)) BETWEEN 1 AND 80)
          OR (result_type='qualitative' AND result_unit IS NULL)
        ),
        CONSTRAINT ck_ptilc_item_criteria CHECK (jsonb_typeof(evaluation_criteria)='object' AND evaluation_criteria <> '{}'::jsonb),
        CONSTRAINT uq_ptilc_item_code UNIQUE(program_id,item_code)
      )
    """)
    op.execute("""
      CREATE TABLE proficiency_testing_samples (
        id SERIAL PRIMARY KEY,
        program_id INTEGER NOT NULL REFERENCES proficiency_testing_programs(id) ON DELETE RESTRICT,
        sample_code VARCHAR(100) NOT NULL,
        product_family VARCHAR(160) NOT NULL,
        sample_description TEXT NOT NULL,
        received_at TIMESTAMPTZ,
        created_by INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        CONSTRAINT ck_ptilc_sample_code CHECK (length(trim(sample_code)) BETWEEN 1 AND 100),
        CONSTRAINT ck_ptilc_sample_family CHECK (length(trim(product_family)) BETWEEN 1 AND 160),
        CONSTRAINT ck_ptilc_sample_description CHECK (length(trim(sample_description)) >= 5),
        CONSTRAINT uq_ptilc_sample_code UNIQUE(program_id,sample_code)
      )
    """)
    op.execute("""
      CREATE FUNCTION guard_ptilc_child_insert() RETURNS trigger LANGUAGE plpgsql AS $function$
      DECLARE current_status VARCHAR(24);
      DECLARE creator_active BOOLEAN;
      BEGIN
        SELECT status INTO current_status FROM proficiency_testing_programs
          WHERE id=NEW.program_id FOR UPDATE;
        IF NOT FOUND OR current_status NOT IN ('planned','in_progress') THEN
          RAISE EXCEPTION 'PT/ILC items and samples can only be added before result submission';
        END IF;
        SELECT is_active INTO creator_active FROM users WHERE id=NEW.created_by FOR UPDATE;
        IF COALESCE(creator_active,false)=false THEN
          RAISE EXCEPTION 'PT/ILC item/sample creator must be active';
        END IF;
        RETURN NEW;
      END;
      $function$
    """)
    for table in ("proficiency_testing_items", "proficiency_testing_samples"):
        op.execute(f"CREATE TRIGGER trg_{table}_insert_guard BEFORE INSERT ON {table} FOR EACH ROW EXECUTE FUNCTION guard_ptilc_child_insert()")
    op.execute("""
      CREATE FUNCTION prevent_ptilc_child_mutation() RETURNS trigger LANGUAGE plpgsql AS $function$
      BEGIN
        RAISE EXCEPTION 'PT/ILC item and sample records are append-only';
      END;
      $function$
    """)
    for table in ("proficiency_testing_items", "proficiency_testing_samples"):
        op.execute(f"CREATE TRIGGER trg_{table}_immutable BEFORE UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION prevent_ptilc_child_mutation()")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS proficiency_testing_samples")
    op.execute("DROP TABLE IF EXISTS proficiency_testing_items")
    op.execute("DROP FUNCTION IF EXISTS prevent_ptilc_child_mutation()")
    op.execute("DROP FUNCTION IF EXISTS guard_ptilc_child_insert()")
