"""Enforce independent-laboratory optocoupler report source, revision and delivery integrity."""

from alembic import op

revision = "0191_lab_opto_report_source_delivery_guard"
down_revision = "0190_lab_reliability_notice_linkage_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_lab_opto_report_insert()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            predecessor RECORD;
            expected_count BIGINT;
            observation_count BIGINT;
            distinct_count BIGINT;
        BEGIN
            IF NEW.status <> 'draft'
               OR NEW.technical_reviewed_by IS NOT NULL
               OR NEW.technical_reviewed_at IS NOT NULL
               OR NEW.approved_by IS NOT NULL
               OR NEW.approved_at IS NOT NULL
               OR NEW.recall_reason IS NOT NULL
               OR NEW.created_by IS NULL
               OR NEW.created_at IS NULL
               OR NEW.version < 1
               OR NULLIF(BTRIM(NEW.report_code), '') IS NULL
               OR NULLIF(BTRIM(NEW.specification_revision), '') IS NULL
               OR jsonb_typeof(NEW.content::jsonb) <> 'object'
               OR jsonb_typeof(NEW.content::jsonb->'observations') <> 'array'
               OR NEW.content::jsonb->>'report_type' <> 'customer_submitted_optocoupler_test'
               OR NEW.content::jsonb->'sample'->>'id' <> NEW.sample_id::text
               OR NEW.content::jsonb->'product'->>'id' <> NEW.product_id::text
               OR NEW.content::jsonb->>'specification_revision' <> NEW.specification_revision
               OR COALESCE(NEW.content::jsonb->>'snapshot_sha256', '') !~ '^[0-9a-f]{64} THEN
                RAISE EXCEPTION 'Laboratory optocoupler report must be an unreviewed draft with a sealed, correctly identified snapshot';
            END IF;

            IF NOT EXISTS (SELECT 1 FROM samples WHERE id = NEW.sample_id)
               OR NOT EXISTS (SELECT 1 FROM ic_products WHERE id = NEW.product_id) THEN
                RAISE EXCEPTION 'Laboratory report sample and product must exist';
            END IF;

            observation_count := jsonb_array_length(NEW.content::jsonb->'observations');
            IF observation_count < 1
               OR (NEW.content::jsonb->>'observation_count')::bigint <> observation_count THEN
                RAISE EXCEPTION 'Laboratory report observation count does not match its snapshot';
            END IF;

            SELECT count(*), count(DISTINCT (value->>'record_id')::bigint)
              INTO observation_count, distinct_count
              FROM jsonb_array_elements(NEW.content::jsonb->'observations') AS observations(value);

            IF observation_count <> distinct_count THEN
                RAISE EXCEPTION 'Laboratory report snapshot contains duplicate source measurement records';
            END IF;

            IF EXISTS (
                SELECT 1
                  FROM jsonb_array_elements(NEW.content::jsonb->'observations') AS observation
                  LEFT JOIN laboratory_optocoupler_test_records record
                    ON record.id = (value->>'record_id')::bigint
                 WHERE record.id IS NULL
                    OR record.sample_id <> NEW.sample_id
                    OR record.product_id <> NEW.product_id
                    OR record.specification_revision <> NEW.specification_revision
            ) THEN
                RAISE EXCEPTION 'Laboratory report observation references a missing or mismatched sample, product or specification record';
            END IF;

            IF NEW.supersedes_report_id IS NULL THEN
                IF NEW.version <> 1 OR NEW.revision_reason IS NOT NULL
                   OR EXISTS (
                        SELECT 1 FROM laboratory_optocoupler_reports
                         WHERE report_code = NEW.report_code
                    ) THEN
                    RAISE EXCEPTION 'An original laboratory report must be version 1 without a predecessor or revision reason';
                END IF;

                SELECT count(*) INTO expected_count
                  FROM laboratory_optocoupler_test_records
                 WHERE sample_id = NEW.sample_id
                   AND product_id = NEW.product_id
                   AND specification_revision = NEW.specification_revision;

                IF expected_count <> observation_count THEN
                    RAISE EXCEPTION 'Original report must include the complete sample measurement record set';
                END IF;
                RETURN NEW;
            END IF;

            SELECT id, report_code, version, sample_id, product_id,
                   specification_revision, status, content
              INTO predecessor
              FROM laboratory_optocoupler_reports
             WHERE id = NEW.supersedes_report_id
             FOR UPDATE;

            IF NOT FOUND OR predecessor.status <> 'approved'
               OR predecessor.report_code <> NEW.report_code
               OR predecessor.version + 1 <> NEW.version
               OR predecessor.sample_id <> NEW.sample_id
               OR predecessor.product_id <> NEW.product_id
               OR predecessor.specification_revision <> NEW.specification_revision
               OR NULLIF(BTRIM(NEW.revision_reason), '') IS NULL
               OR length(btrim(NEW.revision_reason)) < 3
               OR NEW.content::jsonb->>'predecessor_snapshot_report_id' <> predecessor.id::text
               OR NEW.content::jsonb->>'predecessor_snapshot_sha256'
                    IS DISTINCT FROM predecessor.content::jsonb->>'snapshot_sha256' THEN
                RAISE EXCEPTION 'Laboratory report revision must directly supersede the latest approved report and preserve its snapshot reference';
            END IF;

            IF EXISTS (
                SELECT 1
                  FROM (
                    SELECT (value->>'record_id')::bigint AS record_id
                      FROM jsonb_array_elements(NEW.content::jsonb->'observations')
                    EXCEPT
                    SELECT (value->>'record_id')::bigint
                      FROM jsonb_array_elements(predecessor.content::jsonb->'observations')
                  ) changed_ids
                UNION ALL
                SELECT 1
                  FROM (
                    SELECT (value->>'record_id')::bigint AS record_id
                      FROM jsonb_array_elements(predecessor.content::jsonb->'observations')
                    EXCEPT
                    SELECT (value->>'record_id')::bigint
                      FROM jsonb_array_elements(NEW.content::jsonb->'observations')
                  ) removed_ids
            ) THEN
                RAISE EXCEPTION 'A report revision cannot silently add or remove source measurement records';
            END IF;

            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_lab_opto_report_insert_guard
        BEFORE INSERT ON laboratory_optocoupler_reports
        FOR EACH ROW
        EXECUTE FUNCTION guard_lab_opto_report_insert()
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_lab_opto_report_delivery_insert()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            report_row RECORD;
            predecessor_delivery RECORD;
        BEGIN
            SELECT id, status, supersedes_report_id
              INTO report_row
              FROM laboratory_optocoupler_reports
             WHERE id = NEW.report_id
             FOR UPDATE;

            IF NOT FOUND OR report_row.status <> 'approved'
               OR EXISTS (
                    SELECT 1 FROM laboratory_optocoupler_reports
                     WHERE supersedes_report_id = NEW.report_id
               ) THEN
                RAISE EXCEPTION 'Only the current approved laboratory report can be delivered';
            END IF;

            IF NEW.channel NOT IN ('email', 'portal', 'physical')
               OR NULLIF(BTRIM(NEW.recipient_name), '') IS NULL
               OR length(btrim(NEW.evidence_reference)) < 3
               OR NEW.delivered_by IS NULL OR NEW.delivered_at IS NULL
               OR NEW.created_at IS NULL THEN
                RAISE EXCEPTION 'Laboratory report delivery requires a valid recipient, channel, evidence, actor and timestamps';
            END IF;

            IF NEW.channel = 'email'
               AND NULLIF(BTRIM(NEW.recipient_email), '') IS NULL THEN
                RAISE EXCEPTION 'Email delivery requires a recipient email address';
            END IF;

            IF report_row.supersedes_report_id IS NULL THEN
                IF NEW.replaces_delivery_id IS NOT NULL THEN
                    RAISE EXCEPTION 'An original report delivery cannot replace a predecessor delivery';
                END IF;
            ELSE
                IF NEW.replaces_delivery_id IS NULL THEN
                    RAISE EXCEPTION 'A revised report delivery must identify the exact predecessor delivery';
                END IF;

                SELECT id, report_id, recipient_name, recipient_email, channel
                  INTO predecessor_delivery
                  FROM laboratory_optocoupler_report_deliveries
                 WHERE id = NEW.replaces_delivery_id
                 FOR UPDATE;

                IF NOT FOUND
                   OR predecessor_delivery.report_id <> report_row.supersedes_report_id
                   OR predecessor_delivery.recipient_name IS DISTINCT FROM NEW.recipient_name
                   OR predecessor_delivery.recipient_email IS DISTINCT FROM NEW.recipient_email
                   OR predecessor_delivery.channel IS DISTINCT FROM NEW.channel
                   OR EXISTS (
                        SELECT 1 FROM laboratory_optocoupler_report_deliveries
                         WHERE replaces_delivery_id = NEW.replaces_delivery_id
                    ) THEN
                    RAISE EXCEPTION 'Replacement delivery must match one unreplaced predecessor delivery and its exact recipient';
                END IF;
            END IF;

            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_lab_opto_report_delivery_insert_guard
        BEFORE INSERT ON laboratory_optocoupler_report_deliveries
        FOR EACH ROW
        EXECUTE FUNCTION guard_lab_opto_report_delivery_insert()
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_lab_opto_report_artifact_insert()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            delivery_row RECORD;
            report_row RECORD;
        BEGIN
            SELECT id, report_id INTO delivery_row
              FROM laboratory_optocoupler_report_deliveries
             WHERE id = NEW.delivery_id
             FOR UPDATE;

            IF NOT FOUND OR delivery_row.report_id <> NEW.report_id THEN
                RAISE EXCEPTION 'Laboratory report PDF artifact must match its exact delivery';
            END IF;

            SELECT id, status, content INTO report_row
              FROM laboratory_optocoupler_reports
             WHERE id = NEW.report_id
             FOR UPDATE;

            IF NOT FOUND OR report_row.status <> 'approved'
               OR NEW.snapshot_sha256 IS DISTINCT FROM report_row.content::jsonb->>'snapshot_sha256'
               OR NEW.snapshot_sha256 !~ '^[0-9a-f]{64}$'
               OR COALESCE(NEW.pdf_sha256, '') !~ '^[0-9a-f]{64}
               OR octet_length(NEW.pdf_content) < 100
               OR substring(NEW.pdf_content FROM 1 FOR 5) <> convert_to('%PDF-', 'UTF8')
               OR NEW.created_at IS NULL THEN
                RAISE EXCEPTION 'Issued laboratory PDF must preserve the approved report snapshot and contain PDF bytes with valid hash metadata';
            END IF;

            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_lab_opto_report_artifact_insert_guard
        BEFORE INSERT ON laboratory_optocoupler_report_artifacts
        FOR EACH ROW
        EXECUTE FUNCTION guard_lab_opto_report_artifact_insert()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_lab_opto_report_artifact_insert_guard ON laboratory_optocoupler_report_artifacts")
    op.execute("DROP FUNCTION IF EXISTS guard_lab_opto_report_artifact_insert()")
    op.execute("DROP TRIGGER IF EXISTS trg_lab_opto_report_delivery_insert_guard ON laboratory_optocoupler_report_deliveries")
    op.execute("DROP FUNCTION IF EXISTS guard_lab_opto_report_delivery_insert()")
    op.execute("DROP TRIGGER IF EXISTS trg_lab_opto_report_insert_guard ON laboratory_optocoupler_reports")
    op.execute("DROP FUNCTION IF EXISTS guard_lab_opto_report_insert()")
 THEN
                RAISE EXCEPTION 'Laboratory optocoupler report must be an unreviewed draft with a sealed, correctly identified snapshot';
            END IF;

            IF NOT EXISTS (SELECT 1 FROM samples WHERE id = NEW.sample_id)
               OR NOT EXISTS (SELECT 1 FROM ic_products WHERE id = NEW.product_id) THEN
                RAISE EXCEPTION 'Laboratory report sample and product must exist';
            END IF;

            observation_count := jsonb_array_length(NEW.content::jsonb->'observations');
            IF observation_count < 1
               OR (NEW.content::jsonb->>'observation_count')::bigint <> observation_count THEN
                RAISE EXCEPTION 'Laboratory report observation count does not match its snapshot';
            END IF;

            SELECT count(*), count(DISTINCT (value->>'record_id')::bigint)
              INTO observation_count, distinct_count
              FROM jsonb_array_elements(NEW.content::jsonb->'observations') AS observations(value);

            IF observation_count <> distinct_count THEN
                RAISE EXCEPTION 'Laboratory report snapshot contains duplicate source measurement records';
            END IF;

            IF EXISTS (
                SELECT 1
                  FROM jsonb_array_elements(NEW.content::jsonb->'observations') AS observation
                  LEFT JOIN laboratory_optocoupler_test_records record
                    ON record.id = (value->>'record_id')::bigint
                 WHERE record.id IS NULL
                    OR record.sample_id <> NEW.sample_id
                    OR record.product_id <> NEW.product_id
                    OR record.specification_revision <> NEW.specification_revision
            ) THEN
                RAISE EXCEPTION 'Laboratory report observation references a missing or mismatched sample, product or specification record';
            END IF;

            IF NEW.supersedes_report_id IS NULL THEN
                IF NEW.version <> 1 OR NEW.revision_reason IS NOT NULL
                   OR EXISTS (
                        SELECT 1 FROM laboratory_optocoupler_reports
                         WHERE report_code = NEW.report_code
                    ) THEN
                    RAISE EXCEPTION 'An original laboratory report must be version 1 without a predecessor or revision reason';
                END IF;

                SELECT count(*) INTO expected_count
                  FROM laboratory_optocoupler_test_records
                 WHERE sample_id = NEW.sample_id
                   AND product_id = NEW.product_id
                   AND specification_revision = NEW.specification_revision;

                IF expected_count <> observation_count THEN
                    RAISE EXCEPTION 'Original report must include the complete sample measurement record set';
                END IF;
                RETURN NEW;
            END IF;

            SELECT id, report_code, version, sample_id, product_id,
                   specification_revision, status, content
              INTO predecessor
              FROM laboratory_optocoupler_reports
             WHERE id = NEW.supersedes_report_id
             FOR UPDATE;

            IF NOT FOUND OR predecessor.status <> 'approved'
               OR predecessor.report_code <> NEW.report_code
               OR predecessor.version + 1 <> NEW.version
               OR predecessor.sample_id <> NEW.sample_id
               OR predecessor.product_id <> NEW.product_id
               OR predecessor.specification_revision <> NEW.specification_revision
               OR NULLIF(BTRIM(NEW.revision_reason), '') IS NULL
               OR length(btrim(NEW.revision_reason)) < 3
               OR NEW.content::jsonb->>'predecessor_snapshot_report_id' <> predecessor.id::text
               OR NEW.content::jsonb->>'predecessor_snapshot_sha256'
                    IS DISTINCT FROM predecessor.content::jsonb->>'snapshot_sha256' THEN
                RAISE EXCEPTION 'Laboratory report revision must directly supersede the latest approved report and preserve its snapshot reference';
            END IF;

            IF EXISTS (
                SELECT 1
                  FROM (
                    SELECT (value->>'record_id')::bigint AS record_id
                      FROM jsonb_array_elements(NEW.content::jsonb->'observations')
                    EXCEPT
                    SELECT (value->>'record_id')::bigint
                      FROM jsonb_array_elements(predecessor.content::jsonb->'observations')
                  ) changed_ids
                UNION ALL
                SELECT 1
                  FROM (
                    SELECT (value->>'record_id')::bigint AS record_id
                      FROM jsonb_array_elements(predecessor.content::jsonb->'observations')
                    EXCEPT
                    SELECT (value->>'record_id')::bigint
                      FROM jsonb_array_elements(NEW.content::jsonb->'observations')
                  ) removed_ids
            ) THEN
                RAISE EXCEPTION 'A report revision cannot silently add or remove source measurement records';
            END IF;

            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_lab_opto_report_insert_guard
        BEFORE INSERT ON laboratory_optocoupler_reports
        FOR EACH ROW
        EXECUTE FUNCTION guard_lab_opto_report_insert()
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_lab_opto_report_delivery_insert()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            report_row RECORD;
            predecessor_delivery RECORD;
        BEGIN
            SELECT id, status, supersedes_report_id
              INTO report_row
              FROM laboratory_optocoupler_reports
             WHERE id = NEW.report_id
             FOR UPDATE;

            IF NOT FOUND OR report_row.status <> 'approved'
               OR EXISTS (
                    SELECT 1 FROM laboratory_optocoupler_reports
                     WHERE supersedes_report_id = NEW.report_id
               ) THEN
                RAISE EXCEPTION 'Only the current approved laboratory report can be delivered';
            END IF;

            IF NEW.channel NOT IN ('email', 'portal', 'physical')
               OR NULLIF(BTRIM(NEW.recipient_name), '') IS NULL
               OR length(btrim(NEW.evidence_reference)) < 3
               OR NEW.delivered_by IS NULL OR NEW.delivered_at IS NULL
               OR NEW.created_at IS NULL THEN
                RAISE EXCEPTION 'Laboratory report delivery requires a valid recipient, channel, evidence, actor and timestamps';
            END IF;

            IF NEW.channel = 'email'
               AND NULLIF(BTRIM(NEW.recipient_email), '') IS NULL THEN
                RAISE EXCEPTION 'Email delivery requires a recipient email address';
            END IF;

            IF report_row.supersedes_report_id IS NULL THEN
                IF NEW.replaces_delivery_id IS NOT NULL THEN
                    RAISE EXCEPTION 'An original report delivery cannot replace a predecessor delivery';
                END IF;
            ELSE
                IF NEW.replaces_delivery_id IS NULL THEN
                    RAISE EXCEPTION 'A revised report delivery must identify the exact predecessor delivery';
                END IF;

                SELECT id, report_id, recipient_name, recipient_email, channel
                  INTO predecessor_delivery
                  FROM laboratory_optocoupler_report_deliveries
                 WHERE id = NEW.replaces_delivery_id
                 FOR UPDATE;

                IF NOT FOUND
                   OR predecessor_delivery.report_id <> report_row.supersedes_report_id
                   OR predecessor_delivery.recipient_name IS DISTINCT FROM NEW.recipient_name
                   OR predecessor_delivery.recipient_email IS DISTINCT FROM NEW.recipient_email
                   OR predecessor_delivery.channel IS DISTINCT FROM NEW.channel
                   OR EXISTS (
                        SELECT 1 FROM laboratory_optocoupler_report_deliveries
                         WHERE replaces_delivery_id = NEW.replaces_delivery_id
                    ) THEN
                    RAISE EXCEPTION 'Replacement delivery must match one unreplaced predecessor delivery and its exact recipient';
                END IF;
            END IF;

            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_lab_opto_report_delivery_insert_guard
        BEFORE INSERT ON laboratory_optocoupler_report_deliveries
        FOR EACH ROW
        EXECUTE FUNCTION guard_lab_opto_report_delivery_insert()
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_lab_opto_report_artifact_insert()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            delivery_row RECORD;
            report_row RECORD;
        BEGIN
            SELECT id, report_id INTO delivery_row
              FROM laboratory_optocoupler_report_deliveries
             WHERE id = NEW.delivery_id
             FOR UPDATE;

            IF NOT FOUND OR delivery_row.report_id <> NEW.report_id THEN
                RAISE EXCEPTION 'Laboratory report PDF artifact must match its exact delivery';
            END IF;

            SELECT id, status, content INTO report_row
              FROM laboratory_optocoupler_reports
             WHERE id = NEW.report_id
             FOR UPDATE;

            IF NOT FOUND OR report_row.status <> 'approved'
               OR NEW.snapshot_sha256 IS DISTINCT FROM report_row.content::jsonb->>'snapshot_sha256'
               OR NEW.snapshot_sha256 !~ '^[0-9a-f]{64}$'
               OR NEW.pdf_sha256 !~ '^[0-9a-f]{64}$'
               OR octet_length(NEW.pdf_content) < 100
               OR substring(NEW.pdf_content FROM 1 FOR 5) <> convert_to('%PDF-', 'UTF8')
               OR NEW.created_at IS NULL THEN
                RAISE EXCEPTION 'Issued laboratory PDF must preserve the approved report snapshot and contain PDF bytes with valid hash metadata';
            END IF;

            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_lab_opto_report_artifact_insert_guard
        BEFORE INSERT ON laboratory_optocoupler_report_artifacts
        FOR EACH ROW
        EXECUTE FUNCTION guard_lab_opto_report_artifact_insert()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_lab_opto_report_artifact_insert_guard ON laboratory_optocoupler_report_artifacts")
    op.execute("DROP FUNCTION IF EXISTS guard_lab_opto_report_artifact_insert()")
    op.execute("DROP TRIGGER IF EXISTS trg_lab_opto_report_delivery_insert_guard ON laboratory_optocoupler_report_deliveries")
    op.execute("DROP FUNCTION IF EXISTS guard_lab_opto_report_delivery_insert()")
    op.execute("DROP TRIGGER IF EXISTS trg_lab_opto_report_insert_guard ON laboratory_optocoupler_reports")
    op.execute("DROP FUNCTION IF EXISTS guard_lab_opto_report_insert()")

               OR octet_length(NEW.pdf_content) < 100
               OR substring(NEW.pdf_content FROM 1 FOR 5) <> convert_to('%PDF-', 'UTF8')
               OR NEW.created_at IS NULL THEN
                RAISE EXCEPTION 'Issued laboratory PDF must preserve the approved report snapshot and contain PDF bytes with valid hash metadata';
            END IF;

            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_lab_opto_report_artifact_insert_guard
        BEFORE INSERT ON laboratory_optocoupler_report_artifacts
        FOR EACH ROW
        EXECUTE FUNCTION guard_lab_opto_report_artifact_insert()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_lab_opto_report_artifact_insert_guard ON laboratory_optocoupler_report_artifacts")
    op.execute("DROP FUNCTION IF EXISTS guard_lab_opto_report_artifact_insert()")
    op.execute("DROP TRIGGER IF EXISTS trg_lab_opto_report_delivery_insert_guard ON laboratory_optocoupler_report_deliveries")
    op.execute("DROP FUNCTION IF EXISTS guard_lab_opto_report_delivery_insert()")
    op.execute("DROP TRIGGER IF EXISTS trg_lab_opto_report_insert_guard ON laboratory_optocoupler_reports")
    op.execute("DROP FUNCTION IF EXISTS guard_lab_opto_report_insert()")
 THEN
                RAISE EXCEPTION 'Laboratory optocoupler report must be an unreviewed draft with a sealed, correctly identified snapshot';
            END IF;

            IF NOT EXISTS (SELECT 1 FROM samples WHERE id = NEW.sample_id)
               OR NOT EXISTS (SELECT 1 FROM ic_products WHERE id = NEW.product_id) THEN
                RAISE EXCEPTION 'Laboratory report sample and product must exist';
            END IF;

            observation_count := jsonb_array_length(NEW.content::jsonb->'observations');
            IF observation_count < 1
               OR (NEW.content::jsonb->>'observation_count')::bigint <> observation_count THEN
                RAISE EXCEPTION 'Laboratory report observation count does not match its snapshot';
            END IF;

            SELECT count(*), count(DISTINCT (value->>'record_id')::bigint)
              INTO observation_count, distinct_count
              FROM jsonb_array_elements(NEW.content::jsonb->'observations') AS observations(value);

            IF observation_count <> distinct_count THEN
                RAISE EXCEPTION 'Laboratory report snapshot contains duplicate source measurement records';
            END IF;

            IF EXISTS (
                SELECT 1
                  FROM jsonb_array_elements(NEW.content::jsonb->'observations') AS observation
                  LEFT JOIN laboratory_optocoupler_test_records record
                    ON record.id = (value->>'record_id')::bigint
                 WHERE record.id IS NULL
                    OR record.sample_id <> NEW.sample_id
                    OR record.product_id <> NEW.product_id
                    OR record.specification_revision <> NEW.specification_revision
            ) THEN
                RAISE EXCEPTION 'Laboratory report observation references a missing or mismatched sample, product or specification record';
            END IF;

            IF NEW.supersedes_report_id IS NULL THEN
                IF NEW.version <> 1 OR NEW.revision_reason IS NOT NULL
                   OR EXISTS (
                        SELECT 1 FROM laboratory_optocoupler_reports
                         WHERE report_code = NEW.report_code
                    ) THEN
                    RAISE EXCEPTION 'An original laboratory report must be version 1 without a predecessor or revision reason';
                END IF;

                SELECT count(*) INTO expected_count
                  FROM laboratory_optocoupler_test_records
                 WHERE sample_id = NEW.sample_id
                   AND product_id = NEW.product_id
                   AND specification_revision = NEW.specification_revision;

                IF expected_count <> observation_count THEN
                    RAISE EXCEPTION 'Original report must include the complete sample measurement record set';
                END IF;
                RETURN NEW;
            END IF;

            SELECT id, report_code, version, sample_id, product_id,
                   specification_revision, status, content
              INTO predecessor
              FROM laboratory_optocoupler_reports
             WHERE id = NEW.supersedes_report_id
             FOR UPDATE;

            IF NOT FOUND OR predecessor.status <> 'approved'
               OR predecessor.report_code <> NEW.report_code
               OR predecessor.version + 1 <> NEW.version
               OR predecessor.sample_id <> NEW.sample_id
               OR predecessor.product_id <> NEW.product_id
               OR predecessor.specification_revision <> NEW.specification_revision
               OR NULLIF(BTRIM(NEW.revision_reason), '') IS NULL
               OR length(btrim(NEW.revision_reason)) < 3
               OR NEW.content::jsonb->>'predecessor_snapshot_report_id' <> predecessor.id::text
               OR NEW.content::jsonb->>'predecessor_snapshot_sha256'
                    IS DISTINCT FROM predecessor.content::jsonb->>'snapshot_sha256' THEN
                RAISE EXCEPTION 'Laboratory report revision must directly supersede the latest approved report and preserve its snapshot reference';
            END IF;

            IF EXISTS (
                SELECT 1
                  FROM (
                    SELECT (value->>'record_id')::bigint AS record_id
                      FROM jsonb_array_elements(NEW.content::jsonb->'observations')
                    EXCEPT
                    SELECT (value->>'record_id')::bigint
                      FROM jsonb_array_elements(predecessor.content::jsonb->'observations')
                  ) changed_ids
                UNION ALL
                SELECT 1
                  FROM (
                    SELECT (value->>'record_id')::bigint AS record_id
                      FROM jsonb_array_elements(predecessor.content::jsonb->'observations')
                    EXCEPT
                    SELECT (value->>'record_id')::bigint
                      FROM jsonb_array_elements(NEW.content::jsonb->'observations')
                  ) removed_ids
            ) THEN
                RAISE EXCEPTION 'A report revision cannot silently add or remove source measurement records';
            END IF;

            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_lab_opto_report_insert_guard
        BEFORE INSERT ON laboratory_optocoupler_reports
        FOR EACH ROW
        EXECUTE FUNCTION guard_lab_opto_report_insert()
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_lab_opto_report_delivery_insert()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            report_row RECORD;
            predecessor_delivery RECORD;
        BEGIN
            SELECT id, status, supersedes_report_id
              INTO report_row
              FROM laboratory_optocoupler_reports
             WHERE id = NEW.report_id
             FOR UPDATE;

            IF NOT FOUND OR report_row.status <> 'approved'
               OR EXISTS (
                    SELECT 1 FROM laboratory_optocoupler_reports
                     WHERE supersedes_report_id = NEW.report_id
               ) THEN
                RAISE EXCEPTION 'Only the current approved laboratory report can be delivered';
            END IF;

            IF NEW.channel NOT IN ('email', 'portal', 'physical')
               OR NULLIF(BTRIM(NEW.recipient_name), '') IS NULL
               OR length(btrim(NEW.evidence_reference)) < 3
               OR NEW.delivered_by IS NULL OR NEW.delivered_at IS NULL
               OR NEW.created_at IS NULL THEN
                RAISE EXCEPTION 'Laboratory report delivery requires a valid recipient, channel, evidence, actor and timestamps';
            END IF;

            IF NEW.channel = 'email'
               AND NULLIF(BTRIM(NEW.recipient_email), '') IS NULL THEN
                RAISE EXCEPTION 'Email delivery requires a recipient email address';
            END IF;

            IF report_row.supersedes_report_id IS NULL THEN
                IF NEW.replaces_delivery_id IS NOT NULL THEN
                    RAISE EXCEPTION 'An original report delivery cannot replace a predecessor delivery';
                END IF;
            ELSE
                IF NEW.replaces_delivery_id IS NULL THEN
                    RAISE EXCEPTION 'A revised report delivery must identify the exact predecessor delivery';
                END IF;

                SELECT id, report_id, recipient_name, recipient_email, channel
                  INTO predecessor_delivery
                  FROM laboratory_optocoupler_report_deliveries
                 WHERE id = NEW.replaces_delivery_id
                 FOR UPDATE;

                IF NOT FOUND
                   OR predecessor_delivery.report_id <> report_row.supersedes_report_id
                   OR predecessor_delivery.recipient_name IS DISTINCT FROM NEW.recipient_name
                   OR predecessor_delivery.recipient_email IS DISTINCT FROM NEW.recipient_email
                   OR predecessor_delivery.channel IS DISTINCT FROM NEW.channel
                   OR EXISTS (
                        SELECT 1 FROM laboratory_optocoupler_report_deliveries
                         WHERE replaces_delivery_id = NEW.replaces_delivery_id
                    ) THEN
                    RAISE EXCEPTION 'Replacement delivery must match one unreplaced predecessor delivery and its exact recipient';
                END IF;
            END IF;

            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_lab_opto_report_delivery_insert_guard
        BEFORE INSERT ON laboratory_optocoupler_report_deliveries
        FOR EACH ROW
        EXECUTE FUNCTION guard_lab_opto_report_delivery_insert()
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_lab_opto_report_artifact_insert()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            delivery_row RECORD;
            report_row RECORD;
        BEGIN
            SELECT id, report_id INTO delivery_row
              FROM laboratory_optocoupler_report_deliveries
             WHERE id = NEW.delivery_id
             FOR UPDATE;

            IF NOT FOUND OR delivery_row.report_id <> NEW.report_id THEN
                RAISE EXCEPTION 'Laboratory report PDF artifact must match its exact delivery';
            END IF;

            SELECT id, status, content INTO report_row
              FROM laboratory_optocoupler_reports
             WHERE id = NEW.report_id
             FOR UPDATE;

            IF NOT FOUND OR report_row.status <> 'approved'
               OR NEW.snapshot_sha256 IS DISTINCT FROM report_row.content::jsonb->>'snapshot_sha256'
               OR NEW.snapshot_sha256 !~ '^[0-9a-f]{64}$'
               OR NEW.pdf_sha256 !~ '^[0-9a-f]{64}$'
               OR octet_length(NEW.pdf_content) < 100
               OR substring(NEW.pdf_content FROM 1 FOR 5) <> convert_to('%PDF-', 'UTF8')
               OR NEW.created_at IS NULL THEN
                RAISE EXCEPTION 'Issued laboratory PDF must preserve the approved report snapshot and contain PDF bytes with valid hash metadata';
            END IF;

            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_lab_opto_report_artifact_insert_guard
        BEFORE INSERT ON laboratory_optocoupler_report_artifacts
        FOR EACH ROW
        EXECUTE FUNCTION guard_lab_opto_report_artifact_insert()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_lab_opto_report_artifact_insert_guard ON laboratory_optocoupler_report_artifacts")
    op.execute("DROP FUNCTION IF EXISTS guard_lab_opto_report_artifact_insert()")
    op.execute("DROP TRIGGER IF EXISTS trg_lab_opto_report_delivery_insert_guard ON laboratory_optocoupler_report_deliveries")
    op.execute("DROP FUNCTION IF EXISTS guard_lab_opto_report_delivery_insert()")
    op.execute("DROP TRIGGER IF EXISTS trg_lab_opto_report_insert_guard ON laboratory_optocoupler_reports")
    op.execute("DROP FUNCTION IF EXISTS guard_lab_opto_report_insert()")
