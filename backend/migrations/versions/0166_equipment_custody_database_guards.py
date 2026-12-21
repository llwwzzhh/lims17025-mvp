"""Protect equipment and sample custody evidence at the database layer."""

from alembic import op

revision = "0166_equipment_custody_database_guards"
down_revision = "0165_method_change_impact_database_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION reject_equipment_evidence_mutation()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION '% records are append-only equipment evidence and cannot be updated or deleted', TG_TABLE_NAME;
        END;
        $$
    """)
    for table, trigger in (
        ("equipment_calibrations", "trg_equipment_calibrations_append_only"),
        ("equipment_checks", "trg_equipment_checks_append_only"),
        ("equipment_maintenance", "trg_equipment_maintenance_append_only"),
    ):
        op.execute(f"""
            CREATE TRIGGER {trigger}
            BEFORE UPDATE OR DELETE ON {table}
            FOR EACH ROW
            EXECUTE FUNCTION reject_equipment_evidence_mutation()
        """)

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_equipment_usage_record()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Equipment usage records are controlled audit evidence and cannot be deleted';
            END IF;
            IF ROW(
                NEW.equipment_id, NEW.task_id, NEW.operator_user_id,
                NEW.started_at, NEW.purpose, NEW.created_at
            ) IS DISTINCT FROM ROW(
                OLD.equipment_id, OLD.task_id, OLD.operator_user_id,
                OLD.started_at, OLD.purpose, OLD.created_at
            ) THEN
                RAISE EXCEPTION 'Equipment usage identity and start evidence are immutable';
            END IF;
            IF OLD.ended_at IS NOT NULL OR OLD.end_status IS NOT NULL
               OR NEW.ended_at IS NULL
               OR NEW.end_status NOT IN ('completed', 'cancelled')
               OR NEW.ended_at < NEW.started_at THEN
                RAISE EXCEPTION 'Equipment usage permits only one valid open-to-closed transition';
            END IF;
            RETURN NEW;
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER trg_equipment_usage_record_guard
        BEFORE UPDATE OR DELETE ON equipment_usage_records
        FOR EACH ROW
        EXECUTE FUNCTION guard_equipment_usage_record()
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_sample_custody_transfer()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Sample custody transfers are controlled history and cannot be deleted';
            END IF;
            IF ROW(
                NEW.sample_id, NEW.from_location, NEW.to_location,
                NEW.sender_user_id, NEW.recipient_user_id,
                NEW.dispatch_condition, NEW.created_at
            ) IS DISTINCT FROM ROW(
                OLD.sample_id, OLD.from_location, OLD.to_location,
                OLD.sender_user_id, OLD.recipient_user_id,
                OLD.dispatch_condition, OLD.created_at
            ) THEN
                RAISE EXCEPTION 'Sample custody dispatch identity and route are immutable';
            END IF;
            IF OLD.status <> 'pending'
               OR NEW.status NOT IN ('accepted', 'rejected')
               OR NEW.received_condition IS NULL OR btrim(NEW.received_condition) = ''
               OR NEW.confirmed_at IS NULL
               OR (NEW.status = 'rejected' AND (NEW.decision_notes IS NULL OR btrim(NEW.decision_notes) = '')) THEN
                RAISE EXCEPTION 'Sample custody transfer permits only one complete pending-to-accepted/rejected decision';
            END IF;
            RETURN NEW;
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER trg_sample_custody_transfer_guard
        BEFORE UPDATE OR DELETE ON sample_custody_transfers
        FOR EACH ROW
        EXECUTE FUNCTION guard_sample_custody_transfer()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_sample_custody_transfer_guard ON sample_custody_transfers")
    op.execute("DROP FUNCTION IF EXISTS guard_sample_custody_transfer()")
    op.execute("DROP TRIGGER IF EXISTS trg_equipment_usage_record_guard ON equipment_usage_records")
    op.execute("DROP FUNCTION IF EXISTS guard_equipment_usage_record()")
    for table, trigger in (
        ("equipment_maintenance", "trg_equipment_maintenance_append_only"),
        ("equipment_checks", "trg_equipment_checks_append_only"),
        ("equipment_calibrations", "trg_equipment_calibrations_append_only"),
    ):
        op.execute(f"DROP TRIGGER IF EXISTS {trigger} ON {table}")
    op.execute("DROP FUNCTION IF EXISTS reject_equipment_evidence_mutation()")
