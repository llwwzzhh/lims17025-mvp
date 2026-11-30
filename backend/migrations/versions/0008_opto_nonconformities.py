"""Create or extend quality nonconformities with optocoupler traceability."""
from alembic import op
import sqlalchemy as sa

revision = "0008_opto_nonconformities"
down_revision = "0007_opto_retests"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    if "nonconformities" not in tables:
        op.create_table(
            "nonconformities",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("nc_code", sa.String(length=80), nullable=False),
            sa.Column("title", sa.String(length=240), nullable=False),
            sa.Column("description", sa.Text(), nullable=False),
            sa.Column("source", sa.String(length=100), nullable=False),
            sa.Column("task_id", sa.Integer(), sa.ForeignKey("test_tasks.id"), nullable=True),
            sa.Column("sample_id", sa.Integer(), sa.ForeignKey("samples.id"), nullable=True),
            sa.Column("report_id", sa.Integer(), sa.ForeignKey("reports.id"), nullable=True),
            sa.Column("optocoupler_test_record_id", sa.Integer(), sa.ForeignKey("ic_optocoupler_test_records.id"), nullable=True),
            sa.Column("immediate_action", sa.Text(), nullable=True),
            sa.Column("root_cause", sa.Text(), nullable=True),
            sa.Column("corrective_action", sa.Text(), nullable=True),
            sa.Column("effectiveness_check", sa.Text(), nullable=True),
            sa.Column("status", sa.String(length=30), server_default="open", nullable=False),
            sa.Column("owner_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("closed_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
            sa.UniqueConstraint("nc_code", name="uq_nonconformities_nc_code"),
        )
    else:
        columns = {column["name"] for column in inspector.get_columns("nonconformities")}
        if "optocoupler_test_record_id" not in columns:
            op.add_column(
                "nonconformities",
                sa.Column("optocoupler_test_record_id", sa.Integer(), nullable=True),
            )
        foreign_keys = {fk.get("constrained_columns", [None])[0] for fk in inspector.get_foreign_keys("nonconformities")}
        if "optocoupler_test_record_id" not in foreign_keys:
            op.create_foreign_key(
                "fk_nonconformities_optocoupler_test_record",
                "nonconformities",
                "ic_optocoupler_test_records",
                ["optocoupler_test_record_id"],
                ["id"],
            )

    inspector = sa.inspect(bind)
    indexes = {index["name"] for index in inspector.get_indexes("nonconformities")}
    if "ix_nonconformities_optocoupler_test_record_id" not in indexes:
        op.create_index(
            "ix_nonconformities_optocoupler_test_record_id",
            "nonconformities",
            ["optocoupler_test_record_id"],
            unique=True,
        )
    if "ix_nonconformities_nc_code" not in indexes:
        op.create_index("ix_nonconformities_nc_code", "nonconformities", ["nc_code"], unique=True)
    if "ix_nonconformities_task_id" not in indexes:
        op.create_index("ix_nonconformities_task_id", "nonconformities", ["task_id"])
    if "ix_nonconformities_sample_id" not in indexes:
        op.create_index("ix_nonconformities_sample_id", "nonconformities", ["sample_id"])
    if "ix_nonconformities_report_id" not in indexes:
        op.create_index("ix_nonconformities_report_id", "nonconformities", ["report_id"])
    if "ix_nonconformities_status" not in indexes:
        op.create_index("ix_nonconformities_status", "nonconformities", ["status"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "nonconformities" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("nonconformities")}
    if "optocoupler_test_record_id" in columns:
        indexes = {index["name"] for index in inspector.get_indexes("nonconformities")}
        if "ix_nonconformities_optocoupler_test_record_id" in indexes:
            op.drop_index("ix_nonconformities_optocoupler_test_record_id", table_name="nonconformities")
        foreign_keys = [fk for fk in inspector.get_foreign_keys("nonconformities") if fk.get("constrained_columns") == ["optocoupler_test_record_id"]]
        for fk in foreign_keys:
            if fk.get("name"):
                op.drop_constraint(fk["name"], "nonconformities", type_="foreignkey")
        op.drop_column("nonconformities", "optocoupler_test_record_id")
