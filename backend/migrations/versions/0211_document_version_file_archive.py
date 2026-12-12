"""Add immutable SHA-256 archives for controlled document versions."""

from alembic import op
import sqlalchemy as sa

revision = "0211_document_version_file_archive"
down_revision = "0210_controlled_document_database_guards"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if not sa.inspect(op.get_bind()).has_table("document_version_files"):
        op.create_table(
            "document_version_files",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("document_version_id", sa.Integer(), sa.ForeignKey("document_versions.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("storage_key", sa.String(length=80), nullable=False),
            sa.Column("file_name", sa.String(length=255), nullable=False),
            sa.Column("content_type", sa.String(length=160), nullable=False),
            sa.Column("size_bytes", sa.Integer(), nullable=False),
            sa.Column("sha256", sa.String(length=64), nullable=False),
            sa.Column("uploaded_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("document_version_id", name="uq_document_version_file_version"),
            sa.UniqueConstraint("storage_key", name="uq_document_version_files_storage_key"),
            sa.CheckConstraint("length(trim(file_name)) > 0", name="ck_document_version_file_name"),
            sa.CheckConstraint("content_type = 'application/pdf'", name="ck_document_version_file_pdf"),
            sa.CheckConstraint("size_bytes > 0", name="ck_document_version_file_size"),
            sa.CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="ck_document_version_file_sha256"),
            sa.CheckConstraint("storage_key ~ '^[0-9a-f]{32}$'", name="ck_document_version_file_storage_key"),
        )
    if not sa.inspect(op.get_bind()).has_index("ix_document_version_files_document_version_id", table_name="document_version_files"):
        op.create_index("ix_document_version_files_document_version_id", "document_version_files", ["document_version_id"])

    op.execute("""
        CREATE FUNCTION validate_document_version_file_archive()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                FROM document_versions v
                JOIN controlled_documents d ON d.id = v.document_id
                WHERE v.id = NEW.document_version_id
                  AND v.status = 'draft'
                  AND d.status = 'draft'
                  AND d.current_version = v.version
            ) THEN
                RAISE EXCEPTION 'A file may only be archived against the current draft controlled document version';
            END IF;
            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_document_version_file_archive_insert
        BEFORE INSERT ON document_version_files
        FOR EACH ROW EXECUTE FUNCTION validate_document_version_file_archive();
    """)
    op.execute("""
        CREATE FUNCTION guard_document_version_file_archive()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'Controlled document version file archives are immutable';
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_document_version_file_archive_immutable
        BEFORE UPDATE OR DELETE ON document_version_files
        FOR EACH ROW EXECUTE FUNCTION guard_document_version_file_archive();
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_document_version_file_archive_insert ON document_version_files")
    op.execute("DROP FUNCTION IF EXISTS validate_document_version_file_archive()")
    op.execute("DROP TRIGGER IF EXISTS trg_document_version_file_archive_immutable ON document_version_files")
    op.execute("DROP FUNCTION IF EXISTS guard_document_version_file_archive()")
    op.drop_index("ix_document_version_files_document_version_id", table_name="document_version_files")
    op.drop_table("document_version_files")
