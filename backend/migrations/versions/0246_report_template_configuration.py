"""Add versioned report templates with an accreditation placeholder disabled by default."""

from alembic import op
import sqlalchemy as sa


revision = "0246_report_template_configuration"
down_revision = "0245_opto_report_scope_reassessment_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "laboratory_optocoupler_report_templates",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("template_code", sa.String(length=80), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="draft"),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column(
            "include_accreditation_mark_placeholder",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("activated_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("retired_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("template_code", "version", name="uq_lab_opto_report_template_version"),
        sa.CheckConstraint("version > 0", name="ck_lab_opto_report_template_version_positive"),
        sa.CheckConstraint("status IN ('draft', 'active', 'retired')", name="ck_lab_opto_report_template_status"),
    )
    op.create_index(
        "ix_laboratory_optocoupler_report_templates_template_code",
        "laboratory_optocoupler_report_templates",
        ["template_code"],
    )
    op.create_index(
        "ix_laboratory_optocoupler_report_templates_status",
        "laboratory_optocoupler_report_templates",
        ["status"],
    )
    op.create_index(
        "uq_lab_opto_report_template_active",
        "laboratory_optocoupler_report_templates",
        ["template_code"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )
    op.get_bind().exec_driver_sql("""
        INSERT INTO laboratory_optocoupler_report_templates (
            template_code, version, name, status, config,
            include_accreditation_mark_placeholder, created_by, created_at
        ) VALUES (
            'DEFAULT', 1, '默认光电耦合器检测报告', 'active',
            '{"title":"光电耦合器客户样品检测报告","page_size":"A4","orientation":"landscape","show_scope_assessment":true,"show_quality_checklist":true,"show_import_traceability":true}'::json,
            FALSE, NULL, now()
        )
    """)
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_laboratory_optocoupler_report_template()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Report template versions are controlled records and cannot be deleted';
            END IF;
            IF TG_OP = 'INSERT' THEN
                IF NEW.status <> 'draft' OR NEW.version <= 0
                   OR NEW.include_accreditation_mark_placeholder IS NULL
                   OR NEW.created_at IS NULL THEN
                    RAISE EXCEPTION 'New report templates must be complete drafts with explicit placeholder control';
                END IF;
                RETURN NEW;
            END IF;
            IF OLD.status = 'draft' AND NEW.status = 'draft' THEN
                IF ROW(
                    NEW.template_code, NEW.version, NEW.created_by, NEW.created_at,
                    NEW.activated_by, NEW.activated_at, NEW.retired_by, NEW.retired_at
                ) IS DISTINCT FROM ROW(
                    OLD.template_code, OLD.version, OLD.created_by, OLD.created_at,
                    OLD.activated_by, OLD.activated_at, OLD.retired_by, OLD.retired_at
                ) THEN
                    RAISE EXCEPTION 'Draft report template edits cannot rewrite identity or lifecycle provenance';
                END IF;
                RETURN NEW;
            END IF;
            IF OLD.status = 'draft' AND NEW.status = 'active' THEN
                IF ROW(
                    NEW.template_code, NEW.version, NEW.name, NEW.config,
                    NEW.include_accreditation_mark_placeholder, NEW.created_by, NEW.created_at,
                    NEW.retired_by, NEW.retired_at
                ) IS DISTINCT FROM ROW(
                    OLD.template_code, OLD.version, OLD.name, OLD.config,
                    OLD.include_accreditation_mark_placeholder, OLD.created_by, OLD.created_at,
                    OLD.retired_by, OLD.retired_at
                )
                   OR NEW.activated_by IS NULL
                   OR NEW.activated_by <= 0
                   OR NEW.activated_by IS NOT DISTINCT FROM NEW.created_by
                   OR NEW.activated_at IS NULL
                   OR NEW.activated_at > now() THEN
                    RAISE EXCEPTION 'Report template activation requires independent timezone-aware provenance';
                END IF;
                RETURN NEW;
            END IF;
            IF OLD.status = 'active' AND NEW.status = 'retired' THEN
                IF ROW(
                    NEW.template_code, NEW.version, NEW.name, NEW.config,
                    NEW.include_accreditation_mark_placeholder, NEW.created_by, NEW.created_at,
                    NEW.activated_by, NEW.activated_at
                ) IS DISTINCT FROM ROW(
                    OLD.template_code, OLD.version, OLD.name, OLD.config,
                    OLD.include_accreditation_mark_placeholder, OLD.created_by, OLD.created_at,
                    OLD.activated_by, OLD.activated_at
                )
                   OR NEW.retired_by IS NULL
                   OR NEW.retired_by <= 0
                   OR NEW.retired_at IS NULL
                   OR NEW.retired_at > now() THEN
                    RAISE EXCEPTION 'Report template retirement requires immutable configuration and provenance';
                END IF;
                RETURN NEW;
            END IF;
            RAISE EXCEPTION 'Report template lifecycle transition is not permitted';
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_laboratory_optocoupler_report_template_guard
        BEFORE INSERT OR UPDATE OR DELETE ON laboratory_optocoupler_report_templates
        FOR EACH ROW EXECUTE FUNCTION guard_laboratory_optocoupler_report_template()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_laboratory_optocoupler_report_template_guard ON laboratory_optocoupler_report_templates")
    op.execute("DROP FUNCTION IF EXISTS guard_laboratory_optocoupler_report_template()")
    op.drop_index("uq_lab_opto_report_template_active", table_name="laboratory_optocoupler_report_templates")
    op.drop_index("ix_laboratory_optocoupler_report_templates_status", table_name="laboratory_optocoupler_report_templates")
    op.drop_index("ix_laboratory_optocoupler_report_templates_template_code", table_name="laboratory_optocoupler_report_templates")
    op.drop_table("laboratory_optocoupler_report_templates")
