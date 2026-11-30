"""Link quality nonconformities to failed optocoupler test records."""
from alembic import op
import sqlalchemy as sa

revision = "0008_opto_nonconformities"
down_revision = "0007_opto_retests"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {column["name"] for column in inspector.get_columns("nonconformities")}
    if "optocoupler_test_record_id" not in columns:
        op.add_column(
            "nonconformities",
            sa.Column("optocoupler_test_record_id", sa.Integer(), nullable=True),
        )
    inspector = sa.inspect(bind)
    foreign_keys = inspector.get_foreign_keys("nonconformities")
    has_fk = any(
        fk.get("constrained_columns") == ["optocoupler_test_record_id"]
        and fk.get("referred_table") == "ic_optocoupler_test_records"
        for fk in foreign_keys
    )
    if not has_fk:
        op.create_foreign_key(
            "fk_nonconformities_optocoupler_test_record",
            "nonconformities",
            "ic_optocoupler_test_records",
            ["optocoupler_test_record_id"],
            ["id"],
        )
    indexes = {index["name"] for index in sa.inspect(bind).get_indexes("nonconformities")}
    if "ix_nonconformities_optocoupler_test_record_id" not in indexes:
        op.create_index(
            "ix_nonconformities_optocoupler_test_record_id",
            "nonconformities",
            ["optocoupler_test_record_id"],
            unique=True,
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {column["name"] for column in inspector.get_columns("nonconformities")}
    if "optocoupler_test_record_id" not in columns:
        return
    indexes = {index["name"] for index in inspector.get_indexes("nonconformities")}
    if "ix_nonconformities_optocoupler_test_record_id" in indexes:
        op.drop_index("ix_nonconformities_optocoupler_test_record_id", table_name="nonconformities")
    foreign_keys = [
        fk for fk in inspector.get_foreign_keys("nonconformities")
        if fk.get("constrained_columns") == ["optocoupler_test_record_id"]
    ]
    for fk in foreign_keys:
        if fk.get("name"):
            op.drop_constraint(fk["name"], "nonconformities", type_="foreignkey")
    op.drop_column("nonconformities", "optocoupler_test_record_id")
