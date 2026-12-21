"""Validate reliability report customer delivery and issued PDF artifact provenance."""

from alembic import op

revision = "0189_lab_reliability_delivery_insert_guard"
down_revision = "0188_lab_reliability_report_insert_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_lab_reliability_report_delivery_insert()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            report_status TEXT;
        BEGIN
            SELECT status INTO report_status
              FROM laboratory_reliability_reports
             WHERE id = NEW.report_id
             FOR UPDATE;

            IF NOT FOUND OR report_status <> 'approved' THEN
                RAISE EXCEPTION 'Only an approved reliability report can be delivered';
            END IF;

            IF NEW.channel NOT IN ('email', 'portal', 'physical')
               OR NULLIF(BTRIM(NEW.recipient_name), '') IS NULL
               OR length(btrim(NEW.evidence_reference)) < 3
               OR NEW.delivered_by IS NULL
               OR NEW.delivered_at IS NULL
               OR NEW.created_at IS NULL THEN
                RAISE EXCEPTION 'Reliability report delivery requires a valid channel, recipient, evidence, actor and timestamps';
            END IF;

            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_lab_reliability_report_delivery_insert_guard
        BEFORE INSERT ON laboratory_reliability_report_deliveries
        FOR EACH ROW
        EXECUTE FUNCTION guard_lab_reliability_report_delivery_insert()
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_lab_reliability_report_artifact_insert()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            report_row RECORD;
            delivery_row RECORD;
        BEGIN
            SELECT id, report_id INTO delivery_row
              FROM laboratory_reliability_report_deliveries
             WHERE id = NEW.delivery_id
             FOR UPDATE;

            IF NOT FOUND OR delivery_row.report_id <> NEW.report_id THEN
                RAISE EXCEPTION 'Reliability report PDF artifact must match its exact delivery record';
            END IF;

            SELECT id, status, snapshot_sha256 INTO report_row
              FROM laboratory_reliability_reports
             WHERE id = NEW.report_id
             FOR UPDATE;

            IF NOT FOUND OR report_row.status <> 'approved'
               OR NEW.snapshot_sha256 IS DISTINCT FROM report_row.snapshot_sha256
               OR NEW.snapshot_sha256 !~ '^[0-9a-f]{64}$'
               OR NEW.pdf_sha256 !~ '^[0-9a-f]{64}$'
               OR octet_length(NEW.pdf_content) < 100
               OR substring(NEW.pdf_content FROM 1 FOR 5) <> convert_to('%PDF-', 'UTF8')
               OR NEW.created_at IS NULL THEN
                RAISE EXCEPTION 'Issued reliability PDF must preserve the approved report snapshot and valid PDF bytes/hash metadata';
            END IF;

            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_lab_reliability_report_artifact_insert_guard
        BEFORE INSERT ON laboratory_reliability_report_artifacts
        FOR EACH ROW
        EXECUTE FUNCTION guard_lab_reliability_report_artifact_insert()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_lab_reliability_report_artifact_insert_guard ON laboratory_reliability_report_artifacts")
    op.execute("DROP FUNCTION IF EXISTS guard_lab_reliability_report_artifact_insert()")
    op.execute("DROP TRIGGER IF EXISTS trg_lab_reliability_report_delivery_insert_guard ON laboratory_reliability_report_deliveries")
    op.execute("DROP FUNCTION IF EXISTS guard_lab_reliability_report_delivery_insert()")
