"""Seal optocoupler lot reports to approved specifications and immutable source records."""

from alembic import op
import sqlalchemy as sa

revision = "0198_ic_opto_report_source_lineage_guard"
down_revision = "0197_ic_reliability_report_insert_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "ic_optocoupler_reports",
        sa.Column("supersedes_report_id", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        "fk_ic_opto_report_predecessor",
        "ic_optocoupler_reports",
        "ic_optocoupler_reports",
        ["supersedes_report_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_unique_constraint(
        "uq_ic_opto_report_single_successor",
        "ic_optocoupler_reports",
        ["supersedes_report_id"],
    )
    op.create_check_constraint(
        "ck_ic_opto_report_not_own_predecessor",
        "ic_optocoupler_reports",
        "supersedes_report_id IS NULL OR supersedes_report_id <> id",
    )

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_ic_opto_report_insert()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            lot_row RECORD;
            spec_row RECORD;
            predecessor RECORD;
            actual_count BIGINT;
            distinct_count BIGINT;
            pass_count BIGINT;
            fail_count BIGINT;
            complete_unit_count BIGINT;
            expected_count BIGINT;
        BEGIN
            IF NEW.status <> 'draft'
               OR NEW.created_by IS NULL OR NEW.created_at IS NULL
               OR NEW.technical_reviewed_by IS NOT NULL
               OR NEW.technical_reviewed_at IS NOT NULL
               OR NEW.approved_by IS NOT NULL OR NEW.approved_at IS NOT NULL
               OR NEW.version < 1
               OR NULLIF(BTRIM(NEW.report_code), '') IS NULL
               OR NULLIF(BTRIM(NEW.specification_revision), '') IS NULL
               OR jsonb_typeof(NEW.content::jsonb) <> 'object'
               OR NEW.content::jsonb->>'report_type' <> 'optocoupler_lot_test_report'
               OR jsonb_typeof(NEW.content::jsonb->'observations') <> 'array'
               OR jsonb_typeof(NEW.content::jsonb->'summary') <> 'object'
               OR NEW.content::jsonb->'product'->>'id' <> NEW.product_id::text
               OR NEW.content::jsonb->'lot'->>'id' <> NEW.lot_id::text
               OR NEW.content::jsonb->'specification'->>'revision' <> NEW.specification_revision THEN
                RAISE EXCEPTION 'IC optocoupler report must be an unreviewed draft with matching product, lot and specification snapshot';
            END IF;

            SELECT id, product_id, quantity, status
              INTO lot_row
              FROM ic_lots
             WHERE id = NEW.lot_id
             FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'IC optocoupler report lot does not exist';
            END IF;

            IF lot_row.product_id <> NEW.product_id
               OR lot_row.status NOT IN ('tested', 'released')
               OR NEW.content::jsonb->'lot'->>'status_at_report_creation' <> lot_row.status THEN
                RAISE EXCEPTION 'IC optocoupler report must match an eligible lot and its product';
            END IF;

            SELECT id, status, required_sample_quantity, required_test_parameters
              INTO spec_row
              FROM ic_optocoupler_specifications
             WHERE product_id = NEW.product_id
               AND specification_revision = NEW.specification_revision
             FOR UPDATE;

            IF NOT FOUND OR spec_row.status <> 'approved'
               OR spec_row.required_sample_quantity < 1
               OR jsonb_typeof(spec_row.required_test_parameters::jsonb) <> 'array'
               OR jsonb_array_length(spec_row.required_test_parameters::jsonb) < 1
               OR spec_row.required_sample_quantity > lot_row.quantity
               OR NEW.content::jsonb->'specification'->'required_test_parameters'
                    IS DISTINCT FROM spec_row.required_test_parameters::jsonb
               OR (NEW.content::jsonb->'specification'->>'required_sample_quantity')::integer
                    <> spec_row.required_sample_quantity
               OR (NEW.content::jsonb->'sampling'->>'required_unit_count')::integer
                    <> spec_row.required_sample_quantity
               OR NEW.content::jsonb->'sampling'->'required_parameters'
                    IS DISTINCT FROM spec_row.required_test_parameters::jsonb THEN
                RAISE EXCEPTION 'IC optocoupler report requires the exact approved specification sampling plan';
            END IF;

            SELECT count(*),
                   count(DISTINCT (value->>'record_id')::bigint),
                   count(*) FILTER (WHERE value->>'verdict' = 'pass'),
                   count(*) FILTER (WHERE value->>'verdict' = 'fail')
              INTO actual_count, distinct_count, pass_count, fail_count
              FROM jsonb_array_elements(NEW.content::jsonb->'observations') AS observations(value);

            IF actual_count < 1 OR actual_count <> distinct_count
               OR (NEW.content::jsonb->'summary'->>'total')::bigint <> actual_count
               OR (NEW.content::jsonb->'summary'->>'pass')::bigint <> pass_count
               OR (NEW.content::jsonb->'summary'->>'fail')::bigint <> fail_count THEN
                RAISE EXCEPTION 'IC optocoupler report summary does not match its source observation snapshot';
            END IF;

            SELECT count(*) INTO expected_count
              FROM ic_optocoupler_test_records
             WHERE lot_id = NEW.lot_id
               AND product_id = NEW.product_id
               AND specification_revision = NEW.specification_revision;

            IF expected_count <> actual_count THEN
                RAISE EXCEPTION 'IC optocoupler report must include the complete source record set for its lot and specification';
            END IF;

            IF EXISTS (
                SELECT 1
                  FROM jsonb_array_elements(NEW.content::jsonb->'observations') AS observations(value)
                  LEFT JOIN ic_optocoupler_test_records source
                    ON source.id = (value->>'record_id')::bigint
                 WHERE source.id IS NULL
                    OR source.lot_id <> NEW.lot_id
                    OR source.product_id <> NEW.product_id
                    OR source.specification_revision <> NEW.specification_revision
                    OR source.unit_identifier <> value->>'unit_identifier'
                    OR source.parameter_code <> value->>'parameter_code'
                    OR source.measured_value <> (value->>'measured_value')::double precision
                    OR source.unit <> value->>'unit'
                    OR source.lower_limit IS DISTINCT FROM (value->>'lower_limit')::double precision
                    OR source.upper_limit IS DISTINCT FROM (value->>'upper_limit')::double precision
                    OR source.verdict <> value->>'verdict'
                    OR source.test_conditions::jsonb IS DISTINCT FROM value->'test_conditions'
                    OR source.method_document_id <> (value->>'method_document_id')::integer
                    OR source.method_version <> value->>'method_version'
                    OR source.equipment_id IS DISTINCT FROM (value->>'equipment_id')::integer
                    OR source.recorded_by <> (value->>'recorded_by')::integer
                    OR source.measured_at IS DISTINCT FROM (value->>'measured_at')::timestamptz
            ) THEN
                RAISE EXCEPTION 'IC optocoupler report observations do not match immutable source test records';
            END IF;

            SELECT count(*) INTO complete_unit_count
              FROM (
                    SELECT source.unit_identifier
                      FROM ic_optocoupler_test_records source
                     WHERE source.lot_id = NEW.lot_id
                       AND source.product_id = NEW.product_id
                       AND source.specification_revision = NEW.specification_revision
                     GROUP BY source.unit_identifier
                    HAVING NOT EXISTS (
                        SELECT 1
                          FROM jsonb_array_elements_text(spec_row.required_test_parameters::jsonb) AS required(parameter_code)
                         WHERE NOT EXISTS (
                            SELECT 1
                              FROM ic_optocoupler_test_records unit_record
                             WHERE unit_record.lot_id = NEW.lot_id
                               AND unit_record.product_id = NEW.product_id
                               AND unit_record.specification_revision = NEW.specification_revision
                               AND unit_record.unit_identifier = source.unit_identifier
                               AND upper(btrim(unit_record.parameter_code)) = upper(btrim(required.parameter_code))
                         )
                    )
              ) complete_units;

            IF complete_unit_count < spec_row.required_sample_quantity
               OR (NEW.content::jsonb->'sampling'->>'complete_unit_count')::bigint <> complete_unit_count THEN
                RAISE EXCEPTION 'IC optocoupler report does not meet the approved unit and parameter coverage';
            END IF;

            IF NEW.supersedes_report_id IS NULL THEN
                IF NEW.version <> 1 OR NEW.revision_reason IS NOT NULL
                   OR EXISTS (
                        SELECT 1 FROM ic_optocoupler_reports
                         WHERE report_code = NEW.report_code
                    ) THEN
                    RAISE EXCEPTION 'An original IC optocoupler report must be version 1 without a predecessor or revision reason';
                END IF;
                RETURN NEW;
            END IF;

            SELECT id, report_code, version, product_id, lot_id,
                   specification_revision, status
              INTO predecessor
              FROM ic_optocoupler_reports
             WHERE id = NEW.supersedes_report_id
             FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'IC optocoupler report predecessor does not exist';
            END IF;

            IF predecessor.status <> 'approved'
               OR predecessor.report_code <> NEW.report_code
               OR predecessor.version + 1 <> NEW.version
               OR predecessor.product_id <> NEW.product_id
               OR predecessor.lot_id <> NEW.lot_id
               OR predecessor.specification_revision <> NEW.specification_revision
               OR NULLIF(BTRIM(NEW.revision_reason), '') IS NULL
               OR length(btrim(NEW.revision_reason)) < 5
               OR EXISTS (
                    SELECT 1 FROM ic_optocoupler_reports
                     WHERE report_code = NEW.report_code
                       AND version > predecessor.version
               ) THEN
                RAISE EXCEPTION 'IC optocoupler report revision must directly supersede the latest approved version with a meaningful reason';
            END IF;

            IF EXISTS (
                (SELECT (value->>'record_id')::bigint
                   FROM jsonb_array_elements(NEW.content::jsonb->'observations') AS current_rows(value)
                 EXCEPT
                 SELECT (value->>'record_id')::bigint
                   FROM jsonb_array_elements(
                       (SELECT content::jsonb->'observations'
                          FROM ic_optocoupler_reports WHERE id = predecessor.id)
                   ) AS prior_rows(value))
                UNION ALL
                (SELECT (value->>'record_id')::bigint
                   FROM jsonb_array_elements(
                       (SELECT content::jsonb->'observations'
                          FROM ic_optocoupler_reports WHERE id = predecessor.id)
                   ) AS prior_rows(value)
                 EXCEPT
                 SELECT (value->>'record_id')::bigint
                   FROM jsonb_array_elements(NEW.content::jsonb->'observations') AS current_rows(value))
            ) THEN
                RAISE EXCEPTION 'IC optocoupler report revision cannot silently add or remove source test records';
            END IF;

            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_ic_opto_report_insert_guard
        BEFORE INSERT ON ic_optocoupler_reports
        FOR EACH ROW
        EXECUTE FUNCTION guard_ic_opto_report_insert()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_ic_opto_report_insert_guard ON ic_optocoupler_reports")
    op.execute("DROP FUNCTION IF EXISTS guard_ic_opto_report_insert()")
    op.drop_constraint("ck_ic_opto_report_not_own_predecessor", "ic_optocoupler_reports", type_="check")
    op.drop_constraint("uq_ic_opto_report_single_successor", "ic_optocoupler_reports", type_="unique")
    op.drop_constraint("fk_ic_opto_report_predecessor", "ic_optocoupler_reports", type_="foreignkey")
    op.drop_column("ic_optocoupler_reports", "supersedes_report_id")
