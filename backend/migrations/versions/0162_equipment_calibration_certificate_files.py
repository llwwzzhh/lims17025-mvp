"""Archive immutable server-verified equipment calibration certificates."""

from alembic import op
import sqlalchemy as sa

revision = "0162_equipment_calibration_certificate_files"
down_revision = "0161_fa_effectiveness_verification"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "equipment_calibration_certificate_files",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("calibration_id", sa.Integer(), sa.ForeignKey("equipment_calibrations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("storage_key", sa.String(length=80), nullable=False),
        sa.Column("file_name", sa.String(length=255), nullable=False),
        sa.Column("content_type", sa.String(length=160), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("uploaded_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("calibration_id", name="uq_equipment_calibration_certificate_file"),
        sa.UniqueConstraint("storage_key", name="uq_equipment_calibration_certificate_storage_key"),
        sa.CheckConstraint("size_bytes > 0", name="ck_equipment_calibration_certificate_size_positive"),
        sa.CheckConstraint("length(sha256) = 64", name="ck_equipment_calibration_certificate_sha256_length"),
    )
    op.create_index(
        "ix_equipment_calibration_certificate_files_calibration_id",
        "equipment_calibration_certificate_files", ["calibration_id"],
    )
    op.execute("""
        CREATE FUNCTION reject_equipment_calibration_certificate_file_mutation()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $
        BEGIN
            RAISE EXCEPTION 'Equipment calibration certificate files are append-only and cannot be updated or deleted';
        END;
        $
    """)
    op.execute("""
        CREATE TRIGGER trg_equipment_calibration_certificate_files_immutable
        BEFORE UPDATE OR DELETE ON equipment_calibration_certificate_files
        FOR EACH ROW
        EXECUTE FUNCTION reject_equipment_calibration_certificate_file_mutation()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_equipment_calibration_certificate_files_immutable ON equipment_calibration_certificate_files")
    op.execute("DROP FUNCTION IF EXISTS reject_equipment_calibration_certificate_file_mutation()")
    op.drop_index(
        "ix_equipment_calibration_certificate_files_calibration_id",
        table_name="equipment_calibration_certificate_files",
    )
    op.drop_table("equipment_calibration_certificate_files")
