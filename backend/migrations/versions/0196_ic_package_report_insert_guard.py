"""Validate package inspection report snapshots against complete lot inspection evidence."""

from alembic import op
import sqlalchemy as sa

revision = "0196_ic_package_report_insert_guard"
down_revision = "0195_ic_package_inspection_insert_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    has_competing_successors = op.get_bind().execute(sa.text("""
        SELECT EXISTS (
            SELECT 1
              FROM ic_package_inspection_reports
             WHERE supersedes_report_id IS NOT NULL
             GROUP BY supersedes_report_id
            HAVING COUNT(*) > 1
        )
    """)).scalar()
    if has_competing_successors:
        raise RuntimeError("Package inspection report history contains competing direct successors")
    op.create_unique_constraint(
        "uq_ic_package_report_single_successor",
        "ic_package_inspection_reports",
        ["supersedes_report_id"],
    )
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_ic_package_report_insert()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            predecessor RECORD;
            lot_product_id INTEGER;
            expected_count BIGINT;
            snapshot_count BIGINT;
            distinct_count BIGINT;
        BEGIN
            IF NEW.status <> 'draft'
               OR NEW.technical_reviewed_by IS NOT NULL
               OR NEW.technical_reviewed_at IS NOT NULL
               OR NEW.approved_by IS NOT NULL
               OR NEW.approved_at IS NOT NULL
               OR NEW.created_by IS NULL OR NEW.created_at IS NULL
               OR NEW.version < 1
               OR NULLIF(BTRIM(NEW.report_code), '') IS NULL
               OR jsonb_typeof(NEW.content::jsonb) <> 'object'
               OR jsonb_typeof(NEW.content::jsonb->'inspections') <> 'array'
               OR COALESCE(NEW.content::jsonb->>'snapshot_sha256', '') !~ '^[0-9a-f]{64}$'
               OR NEW.content::jsonb->'lot'->>'id' <> NEW.lot_id::text THEN
                RAISE EXCEPTION 'Package inspection report must be a sealed, unreviewed draft with exact lot identity';
            END IF;

            SELECT product_id INTO lot_product_id
              FROM ic_lots
             WHERE id = NEW.lot_id
             FOR UPDATE;

            IF NOT FOUND
               OR NEW.content::jsonb->'product'->>'id' <> lot_product_id::text THEN
                RAISE EXCEPTION 'Package report product snapshot must match the report lot';
            END IF;

            snapshot_count := jsonb_array_length(NEW.content::jsonb->'inspections');
            IF snapshot_count < 1
               OR (NEW.content::jsonb->'summary'->>'total')::bigint <> snapshot_count THEN
                RAISE EXCEPTION 'Package report inspection count does not match its snapshot';
            END IF;

            SELECT count(*), count(DISTINCT (value->>'id')::bigint)
              INTO snapshot_count, distinct_count
              FROM jsonb_array_elements(NEW.content::jsonb->'inspections') AS inspections(value);

            IF snapshot_count <> distinct_count THEN
                RAISE EXCEPTION 'Package report contains duplicate source inspection records';
            END IF;

            IF EXISTS (
                SELECT 1
                  FROM jsonb_array_elements(NEW.content::jsonb->'inspections') AS inspections(value)
                  LEFT JOIN ic_package_inspections inspection
                    ON inspection.id = (value->>'id')::bigint
                 WHERE inspection.id IS NULL
                    OR inspection.lot_id <> NEW.lot_id
                    OR inspection.product_id <> lot_product_id
            ) THEN
                RAISE EXCEPTION 'Package report references an inspection outside its exact lot and product';
            END IF;

            IF NEW.supersedes_report_id IS NULL THEN
                IF NEW.version <> 1 OR NEW.revision_reason IS NOT NULL
                   OR EXISTS (
                        SELECT 1 FROM ic_package_inspection_reports
                         WHERE report_code = NEW.report_code
                    ) THEN
                    RAISE EXCEPTION 'An original package report must be version 1 without a predecessor or revision reason';
                END IF;

                SELECT count(*) INTO expected_count
                  FROM ic_package_inspections
                 WHERE lot_id = NEW.lot_id;

                IF expected_count <> snapshot_count THEN
                    RAISE EXCEPTION 'Original package report must include the complete lot inspection record set';
                END IF;
                RETURN NEW;
            END IF;

            SELECT id, report_code, version, lot_id, status, content
              INTO predecessor
              FROM ic_package_inspection_reports
             WHERE id = NEW.supersedes_report_id
             FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'Package report predecessor does not exist';
            END IF;

            IF predecessor.status <> 'approved'
               OR predecessor.report_code <> NEW.report_code
               OR predecessor.version + 1 <> NEW.version
               OR predecessor.lot_id <> NEW.lot_id
               OR NULLIF(BTRIM(NEW.revision_reason), '') IS NULL\n               OR length(btrim(NEW.revision_reason)) < 3
               OR NEW.content::jsonb->'revision'->>'reason' <> NEW.revision_reason
               OR NEW.content::jsonb->'revision'->>'supersedes_report_id' <> predecessor.id::text
               OR NEW.content::jsonb->'revision'->>'supersedes_version' <> predecessor.version::text THEN
                RAISE EXCEPTION 'Package report revision must directly supersede the latest approved version with matching revision evidence';
            END IF;

            IF EXISTS (
                (SELECT (value->>'id')::bigint
                   FROM jsonb_array_elements(NEW.content::jsonb->'inspections') AS current_rows(value)
                 EXCEPT
                 SELECT (value->>'id')::bigint
                   FROM jsonb_array_elements(predecessor.content::jsonb->'inspections') AS prior_rows(value))
                UNION ALL
                (SELECT (value->>'id')::bigint
                   FROM jsonb_array_elements(predecessor.content::jsonb->'inspections') AS prior_rows(value)
                 EXCEPT
                 SELECT (value->>'id')::bigint
                   FROM jsonb_array_elements(NEW.content::jsonb->'inspections') AS current_rows(value))
            ) THEN
                RAISE EXCEPTION 'Package report revision cannot silently add or remove source inspection records';
            END IF;

            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_ic_package_report_insert_guard
        BEFORE INSERT ON ic_package_inspection_reports
        FOR EACH ROW
        EXECUTE FUNCTION guard_ic_package_report_insert()
    """)


def downgrade() -> None:
    op.drop_constraint(
        "uq_ic_package_report_single_successor",
        "ic_package_inspection_reports",
        type_="unique",
    )
    op.execute("DROP TRIGGER IF EXISTS trg_ic_package_report_insert_guard ON ic_package_inspection_reports")
    op.execute("DROP FUNCTION IF EXISTS guard_ic_package_report_insert()")
