"""Frozen initial PostgreSQL schema captured from the 0001 baseline database.

This revision contains explicit DDL only. Later model changes belong in later
Alembic revisions and must never be imported dynamically from ORM metadata.
"""
from alembic import op
import sqlalchemy as sa

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(sa.schema.CreateSequence(sa.Sequence('customers_id_seq', schema='public', data_type=sa.Integer())))
    op.create_table(
        'customers',
        sa.Column('id', sa.Integer(), server_default=sa.text("nextval('public.customers_id_seq'::regclass)"), nullable=False),
        sa.Column('customer_code', sa.String(length=40), nullable=False),
        sa.Column('name', sa.String(length=200), nullable=False),
        sa.Column('contact_name', sa.String(length=160), nullable=True),
        sa.Column('email', sa.String(length=254), nullable=True),
        sa.Column('phone', sa.String(length=40), nullable=True),
        sa.Column('address', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id', name='customers_pkey'),
    )
    op.execute(sa.text('ALTER SEQUENCE public.customers_id_seq OWNED BY public.customers.id'))
    op.execute(sa.schema.CreateSequence(sa.Sequence('roles_id_seq', schema='public', data_type=sa.Integer())))
    op.create_table(
        'roles',
        sa.Column('id', sa.Integer(), server_default=sa.text("nextval('public.roles_id_seq'::regclass)"), nullable=False),
        sa.Column('key', sa.String(length=60), nullable=False),
        sa.Column('name', sa.String(length=120), nullable=False),
        sa.Column('permissions', sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint('id', name='roles_pkey'),
    )
    op.execute(sa.text('ALTER SEQUENCE public.roles_id_seq OWNED BY public.roles.id'))
    op.execute(sa.schema.CreateSequence(sa.Sequence('users_id_seq', schema='public', data_type=sa.Integer())))
    op.create_table(
        'users',
        sa.Column('id', sa.Integer(), server_default=sa.text("nextval('public.users_id_seq'::regclass)"), nullable=False),
        sa.Column('username', sa.String(length=80), nullable=False),
        sa.Column('full_name', sa.String(length=160), nullable=False),
        sa.Column('password_hash', sa.String(length=255), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id', name='users_pkey'),
    )
    op.execute(sa.text('ALTER SEQUENCE public.users_id_seq OWNED BY public.users.id'))
    op.execute(sa.schema.CreateSequence(sa.Sequence('audit_logs_id_seq', schema='public', data_type=sa.Integer())))
    op.create_table(
        'audit_logs',
        sa.Column('id', sa.Integer(), server_default=sa.text("nextval('public.audit_logs_id_seq'::regclass)"), nullable=False),
        sa.Column('actor_user_id', sa.Integer(), nullable=True),
        sa.Column('action', sa.String(length=100), nullable=False),
        sa.Column('entity_type', sa.String(length=100), nullable=False),
        sa.Column('entity_id', sa.String(length=100), nullable=True),
        sa.Column('details', sa.JSON(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id', name='audit_logs_pkey'),
        sa.ForeignKeyConstraint(['actor_user_id'], ['users.id'], name='audit_logs_actor_user_id_fkey', ondelete='RESTRICT'),
    )
    op.execute(sa.text('ALTER SEQUENCE public.audit_logs_id_seq OWNED BY public.audit_logs.id'))
    op.execute(sa.schema.CreateSequence(sa.Sequence('contracts_id_seq', schema='public', data_type=sa.Integer())))
    op.create_table(
        'contracts',
        sa.Column('id', sa.Integer(), server_default=sa.text("nextval('public.contracts_id_seq'::regclass)"), nullable=False),
        sa.Column('contract_code', sa.String(length=60), nullable=False),
        sa.Column('customer_id', sa.Integer(), nullable=False),
        sa.Column('scope', sa.Text(), nullable=False),
        sa.Column('method_requirements', sa.JSON(), nullable=False),
        sa.Column('review_status', sa.String(length=30), nullable=False),
        sa.Column('review_notes', sa.Text(), nullable=True),
        sa.Column('review_checklist', sa.JSON(), nullable=False),
        sa.Column('reviewed_by', sa.Integer(), nullable=True),
        sa.Column('reviewed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_by', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id', name='contracts_pkey'),
        sa.ForeignKeyConstraint(['created_by'], ['users.id'], name='contracts_created_by_fkey'),
        sa.ForeignKeyConstraint(['customer_id'], ['customers.id'], name='contracts_customer_id_fkey'),
        sa.ForeignKeyConstraint(['reviewed_by'], ['users.id'], name='contracts_reviewed_by_fkey'),
    )
    op.execute(sa.text('ALTER SEQUENCE public.contracts_id_seq OWNED BY public.contracts.id'))
    op.execute(sa.schema.CreateSequence(sa.Sequence('controlled_documents_id_seq', schema='public', data_type=sa.Integer())))
    op.create_table(
        'controlled_documents',
        sa.Column('id', sa.Integer(), server_default=sa.text("nextval('public.controlled_documents_id_seq'::regclass)"), nullable=False),
        sa.Column('document_code', sa.String(length=60), nullable=False),
        sa.Column('title', sa.String(length=240), nullable=False),
        sa.Column('document_type', sa.String(length=40), nullable=False),
        sa.Column('current_version', sa.String(length=40), nullable=False),
        sa.Column('status', sa.String(length=30), nullable=False),
        sa.Column('created_by', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id', name='controlled_documents_pkey'),
        sa.ForeignKeyConstraint(['created_by'], ['users.id'], name='controlled_documents_created_by_fkey'),
    )
    op.execute(sa.text('ALTER SEQUENCE public.controlled_documents_id_seq OWNED BY public.controlled_documents.id'))
    op.execute(sa.schema.CreateSequence(sa.Sequence('equipment_id_seq', schema='public', data_type=sa.Integer())))
    op.create_table(
        'equipment',
        sa.Column('id', sa.Integer(), server_default=sa.text("nextval('public.equipment_id_seq'::regclass)"), nullable=False),
        sa.Column('equipment_code', sa.String(length=60), nullable=False),
        sa.Column('name', sa.String(length=200), nullable=False),
        sa.Column('model', sa.String(length=120), nullable=True),
        sa.Column('serial_number', sa.String(length=120), nullable=True),
        sa.Column('location', sa.String(length=200), nullable=True),
        sa.Column('status', sa.String(length=30), nullable=False),
        sa.Column('calibration_due_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('maintenance_due_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('created_by', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id', name='equipment_pkey'),
        sa.ForeignKeyConstraint(['created_by'], ['users.id'], name='equipment_created_by_fkey'),
    )
    op.execute(sa.text('ALTER SEQUENCE public.equipment_id_seq OWNED BY public.equipment.id'))
    op.execute(sa.schema.CreateSequence(sa.Sequence('system_validation_records_id_seq', schema='public', data_type=sa.Integer())))
    op.create_table(
        'system_validation_records',
        sa.Column('id', sa.Integer(), server_default=sa.text("nextval('public.system_validation_records_id_seq'::regclass)"), nullable=False),
        sa.Column('validation_code', sa.String(length=80), nullable=False),
        sa.Column('system_version', sa.String(length=80), nullable=False),
        sa.Column('scope', sa.Text(), nullable=False),
        sa.Column('test_summary', sa.Text(), nullable=False),
        sa.Column('outcome', sa.String(length=30), nullable=False),
        sa.Column('evidence_reference', sa.String(length=500), nullable=True),
        sa.Column('performed_by', sa.Integer(), nullable=False),
        sa.Column('approved_by', sa.Integer(), nullable=True),
        sa.Column('performed_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('approved_at', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('id', name='system_validation_records_pkey'),
        sa.ForeignKeyConstraint(['approved_by'], ['users.id'], name='system_validation_records_approved_by_fkey'),
        sa.ForeignKeyConstraint(['performed_by'], ['users.id'], name='system_validation_records_performed_by_fkey'),
    )
    op.execute(sa.text('ALTER SEQUENCE public.system_validation_records_id_seq OWNED BY public.system_validation_records.id'))
    op.create_table(
        'user_roles',
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('role_id', sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint('user_id', 'role_id', name='user_roles_pkey'),
        sa.ForeignKeyConstraint(['role_id'], ['roles.id'], name='user_roles_role_id_fkey', ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='user_roles_user_id_fkey', ondelete='CASCADE'),
    )
    op.execute(sa.schema.CreateSequence(sa.Sequence('document_retirement_requests_id_seq', schema='public', data_type=sa.Integer())))
    op.create_table(
        'document_retirement_requests',
        sa.Column('id', sa.Integer(), server_default=sa.text("nextval('public.document_retirement_requests_id_seq'::regclass)"), nullable=False),
        sa.Column('document_id', sa.Integer(), nullable=False),
        sa.Column('reason', sa.Text(), nullable=False),
        sa.Column('replacement_document_id', sa.Integer(), nullable=True),
        sa.Column('requested_by', sa.Integer(), nullable=False),
        sa.Column('requested_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('status', sa.String(length=20), server_default='pending', nullable=False),
        sa.Column('decided_by', sa.Integer(), nullable=True),
        sa.Column('decided_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('decision_notes', sa.Text(), nullable=True),
        sa.CheckConstraint("((((status)::text = 'pending'::text) AND (decided_by IS NULL) AND (decided_at IS NULL)) OR (((status)::text = ANY ((ARRAY['approved'::character varying, 'rejected'::character varying])::text[])) AND (decided_by IS NOT NULL) AND (decided_at IS NOT NULL)))", name='ck_document_retirement_decision_pair'),
        sa.CheckConstraint('((replacement_document_id IS NULL) OR (replacement_document_id <> document_id))', name='ck_document_retirement_not_self_replacement'),
        sa.CheckConstraint('(length(btrim(reason)) >= 10)', name='ck_document_retirement_request_reason'),
        sa.CheckConstraint("((status)::text = ANY ((ARRAY['pending'::character varying, 'approved'::character varying, 'rejected'::character varying])::text[]))", name='ck_document_retirement_request_status'),
        sa.PrimaryKeyConstraint('id', name='document_retirement_requests_pkey'),
        sa.ForeignKeyConstraint(['decided_by'], ['users.id'], name='document_retirement_requests_decided_by_fkey', ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['document_id'], ['controlled_documents.id'], name='document_retirement_requests_document_id_fkey', ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['replacement_document_id'], ['controlled_documents.id'], name='document_retirement_requests_replacement_document_id_fkey', ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['requested_by'], ['users.id'], name='document_retirement_requests_requested_by_fkey', ondelete='RESTRICT'),
    )
    op.execute(sa.text('ALTER SEQUENCE public.document_retirement_requests_id_seq OWNED BY public.document_retirement_requests.id'))
    op.execute(sa.schema.CreateSequence(sa.Sequence('document_versions_id_seq', schema='public', data_type=sa.Integer())))
    op.create_table(
        'document_versions',
        sa.Column('id', sa.Integer(), server_default=sa.text("nextval('public.document_versions_id_seq'::regclass)"), nullable=False),
        sa.Column('document_id', sa.Integer(), nullable=False),
        sa.Column('version', sa.String(length=40), nullable=False),
        sa.Column('change_summary', sa.Text(), nullable=False),
        sa.Column('file_reference', sa.String(length=500), nullable=True),
        sa.Column('status', sa.String(length=30), nullable=False),
        sa.Column('approved_by', sa.Integer(), nullable=True),
        sa.Column('approved_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_by', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id', name='document_versions_pkey'),
        sa.UniqueConstraint('document_id', 'version', name='uq_document_versions_document_version'),
        sa.ForeignKeyConstraint(['approved_by'], ['users.id'], name='document_versions_approved_by_fkey'),
        sa.ForeignKeyConstraint(['created_by'], ['users.id'], name='document_versions_created_by_fkey'),
        sa.ForeignKeyConstraint(['document_id'], ['controlled_documents.id'], name='document_versions_document_id_fkey', ondelete='RESTRICT'),
    )
    op.execute(sa.text('ALTER SEQUENCE public.document_versions_id_seq OWNED BY public.document_versions.id'))
    op.execute(sa.schema.CreateSequence(sa.Sequence('samples_id_seq', schema='public', data_type=sa.Integer())))
    op.create_table(
        'samples',
        sa.Column('id', sa.Integer(), server_default=sa.text("nextval('public.samples_id_seq'::regclass)"), nullable=False),
        sa.Column('sample_code', sa.String(length=80), nullable=False),
        sa.Column('customer_id', sa.Integer(), nullable=False),
        sa.Column('contract_id', sa.Integer(), nullable=False),
        sa.Column('manufacturer', sa.String(length=200), nullable=True),
        sa.Column('model', sa.String(length=200), nullable=False),
        sa.Column('lot_number', sa.String(length=120), nullable=True),
        sa.Column('serial_number', sa.String(length=120), nullable=True),
        sa.Column('quantity', sa.Integer(), nullable=False),
        sa.Column('condition_on_receipt', sa.Text(), nullable=True),
        sa.Column('receipt_status', sa.String(length=30), nullable=False),
        sa.Column('current_location', sa.String(length=200), nullable=True),
        sa.Column('status', sa.String(length=30), nullable=False),
        sa.Column('received_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('created_by', sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint('id', name='samples_pkey'),
        sa.ForeignKeyConstraint(['contract_id'], ['contracts.id'], name='samples_contract_id_fkey'),
        sa.ForeignKeyConstraint(['created_by'], ['users.id'], name='samples_created_by_fkey'),
        sa.ForeignKeyConstraint(['customer_id'], ['customers.id'], name='samples_customer_id_fkey'),
    )
    op.execute(sa.text('ALTER SEQUENCE public.samples_id_seq OWNED BY public.samples.id'))
    op.execute(sa.schema.CreateSequence(sa.Sequence('test_templates_id_seq', schema='public', data_type=sa.Integer())))
    op.create_table(
        'test_templates',
        sa.Column('id', sa.Integer(), server_default=sa.text("nextval('public.test_templates_id_seq'::regclass)"), nullable=False),
        sa.Column('template_code', sa.String(length=60), nullable=False),
        sa.Column('name', sa.String(length=200), nullable=False),
        sa.Column('test_type', sa.String(length=100), nullable=False),
        sa.Column('method_document_id', sa.Integer(), nullable=True),
        sa.Column('method_version', sa.String(length=40), nullable=True),
        sa.Column('parameters', sa.JSON(), nullable=False),
        sa.Column('acceptance_criteria', sa.JSON(), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=False),
        sa.Column('created_by', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id', name='test_templates_pkey'),
        sa.ForeignKeyConstraint(['created_by'], ['users.id'], name='test_templates_created_by_fkey'),
        sa.ForeignKeyConstraint(['method_document_id'], ['controlled_documents.id'], name='test_templates_method_document_id_fkey'),
    )
    op.execute(sa.text('ALTER SEQUENCE public.test_templates_id_seq OWNED BY public.test_templates.id'))
    op.execute(sa.schema.CreateSequence(sa.Sequence('sample_events_id_seq', schema='public', data_type=sa.Integer())))
    op.create_table(
        'sample_events',
        sa.Column('id', sa.Integer(), server_default=sa.text("nextval('public.sample_events_id_seq'::regclass)"), nullable=False),
        sa.Column('sample_id', sa.Integer(), nullable=False),
        sa.Column('event_type', sa.String(length=40), nullable=False),
        sa.Column('location', sa.String(length=200), nullable=True),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('actor_user_id', sa.Integer(), nullable=False),
        sa.Column('occurred_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id', name='sample_events_pkey'),
        sa.ForeignKeyConstraint(['actor_user_id'], ['users.id'], name='sample_events_actor_user_id_fkey'),
        sa.ForeignKeyConstraint(['sample_id'], ['samples.id'], name='sample_events_sample_id_fkey', ondelete='RESTRICT'),
    )
    op.execute(sa.text('ALTER SEQUENCE public.sample_events_id_seq OWNED BY public.sample_events.id'))
    op.execute(sa.schema.CreateSequence(sa.Sequence('test_tasks_id_seq', schema='public', data_type=sa.Integer())))
    op.create_table(
        'test_tasks',
        sa.Column('id', sa.Integer(), server_default=sa.text("nextval('public.test_tasks_id_seq'::regclass)"), nullable=False),
        sa.Column('task_code', sa.String(length=60), nullable=False),
        sa.Column('sample_id', sa.Integer(), nullable=False),
        sa.Column('template_id', sa.Integer(), nullable=False),
        sa.Column('equipment_id', sa.Integer(), nullable=True),
        sa.Column('method_version', sa.String(length=40), nullable=True),
        sa.Column('status', sa.String(length=30), server_default='planned', nullable=False),
        sa.Column('assigned_to', sa.Integer(), nullable=True),
        sa.Column('created_by', sa.Integer(), nullable=False),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id', name='test_tasks_pkey'),
        sa.ForeignKeyConstraint(['assigned_to'], ['users.id'], name='test_tasks_assigned_to_fkey'),
        sa.ForeignKeyConstraint(['created_by'], ['users.id'], name='test_tasks_created_by_fkey'),
        sa.ForeignKeyConstraint(['equipment_id'], ['equipment.id'], name='test_tasks_equipment_id_fkey'),
        sa.ForeignKeyConstraint(['sample_id'], ['samples.id'], name='test_tasks_sample_id_fkey'),
        sa.ForeignKeyConstraint(['template_id'], ['test_templates.id'], name='test_tasks_template_id_fkey'),
    )
    op.execute(sa.text('ALTER SEQUENCE public.test_tasks_id_seq OWNED BY public.test_tasks.id'))
    op.execute(sa.schema.CreateSequence(sa.Sequence('raw_data_records_id_seq', schema='public', data_type=sa.Integer())))
    op.create_table(
        'raw_data_records',
        sa.Column('id', sa.Integer(), server_default=sa.text("nextval('public.raw_data_records_id_seq'::regclass)"), nullable=False),
        sa.Column('task_id', sa.Integer(), nullable=False),
        sa.Column('sample_id', sa.Integer(), nullable=False),
        sa.Column('record_type', sa.String(length=60), nullable=False),
        sa.Column('values', sa.JSON(), nullable=False),
        sa.Column('source_filename', sa.String(length=255), nullable=True),
        sa.Column('source_sha256', sa.String(length=64), nullable=True),
        sa.Column('values_sha256', sa.String(length=64), nullable=True),
        sa.Column('recorded_by', sa.Integer(), nullable=False),
        sa.Column('recorded_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id', name='raw_data_records_pkey'),
        sa.ForeignKeyConstraint(['recorded_by'], ['users.id'], name='raw_data_records_recorded_by_fkey'),
        sa.ForeignKeyConstraint(['sample_id'], ['samples.id'], name='raw_data_records_sample_id_fkey'),
        sa.ForeignKeyConstraint(['task_id'], ['test_tasks.id'], name='raw_data_records_task_id_fkey'),
    )
    op.execute(sa.text('ALTER SEQUENCE public.raw_data_records_id_seq OWNED BY public.raw_data_records.id'))
    op.execute(sa.schema.CreateSequence(sa.Sequence('reports_id_seq', schema='public', data_type=sa.Integer())))
    op.create_table(
        'reports',
        sa.Column('id', sa.Integer(), server_default=sa.text("nextval('public.reports_id_seq'::regclass)"), nullable=False),
        sa.Column('report_code', sa.String(length=80), nullable=False),
        sa.Column('task_id', sa.Integer(), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('status', sa.String(length=30), nullable=False),
        sa.Column('content', sa.JSON(), nullable=False),
        sa.Column('revision_reason', sa.Text(), nullable=True),
        sa.Column('superseded_by_report_id', sa.Integer(), nullable=True),
        sa.Column('created_by', sa.Integer(), nullable=False),
        sa.Column('approved_by', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('approved_at', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('id', name='reports_pkey'),
        sa.UniqueConstraint('report_code', 'version', name='uq_reports_report_code_version'),
        sa.ForeignKeyConstraint(['approved_by'], ['users.id'], name='reports_approved_by_fkey'),
        sa.ForeignKeyConstraint(['created_by'], ['users.id'], name='reports_created_by_fkey'),
        sa.ForeignKeyConstraint(['superseded_by_report_id'], ['reports.id'], name='reports_superseded_by_report_id_fkey', ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['task_id'], ['test_tasks.id'], name='reports_task_id_fkey'),
    )
    op.execute(sa.text('ALTER SEQUENCE public.reports_id_seq OWNED BY public.reports.id'))
    op.execute(sa.schema.CreateSequence(sa.Sequence('workflow_reviews_id_seq', schema='public', data_type=sa.Integer())))
    op.create_table(
        'workflow_reviews',
        sa.Column('id', sa.Integer(), server_default=sa.text("nextval('public.workflow_reviews_id_seq'::regclass)"), nullable=False),
        sa.Column('task_id', sa.Integer(), nullable=False),
        sa.Column('stage', sa.String(length=30), nullable=False),
        sa.Column('decision', sa.String(length=30), nullable=False),
        sa.Column('comments', sa.Text(), nullable=True),
        sa.Column('reviewer_id', sa.Integer(), nullable=False),
        sa.Column('reviewed_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id', name='workflow_reviews_pkey'),
        sa.ForeignKeyConstraint(['reviewer_id'], ['users.id'], name='workflow_reviews_reviewer_id_fkey'),
        sa.ForeignKeyConstraint(['task_id'], ['test_tasks.id'], name='workflow_reviews_task_id_fkey'),
    )
    op.execute(sa.text('ALTER SEQUENCE public.workflow_reviews_id_seq OWNED BY public.workflow_reviews.id'))
    op.execute(sa.schema.CreateSequence(sa.Sequence('data_corrections_id_seq', schema='public', data_type=sa.Integer())))
    op.create_table(
        'data_corrections',
        sa.Column('id', sa.Integer(), server_default=sa.text("nextval('public.data_corrections_id_seq'::regclass)"), nullable=False),
        sa.Column('raw_data_id', sa.Integer(), nullable=False),
        sa.Column('previous_values', sa.JSON(), nullable=False),
        sa.Column('corrected_values', sa.JSON(), nullable=False),
        sa.Column('previous_values_sha256', sa.String(length=64), nullable=True),
        sa.Column('corrected_values_sha256', sa.String(length=64), nullable=True),
        sa.Column('reason', sa.Text(), nullable=False),
        sa.Column('corrected_by', sa.Integer(), nullable=False),
        sa.Column('corrected_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('reviewed_by', sa.Integer(), nullable=True),
        sa.Column('reviewed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('review_notes', sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint('id', name='data_corrections_pkey'),
        sa.ForeignKeyConstraint(['corrected_by'], ['users.id'], name='data_corrections_corrected_by_fkey'),
        sa.ForeignKeyConstraint(['raw_data_id'], ['raw_data_records.id'], name='data_corrections_raw_data_id_fkey'),
        sa.ForeignKeyConstraint(['reviewed_by'], ['users.id'], name='data_corrections_reviewed_by_fkey'),
    )
    op.execute(sa.text('ALTER SEQUENCE public.data_corrections_id_seq OWNED BY public.data_corrections.id'))
    op.execute(sa.schema.CreateSequence(sa.Sequence('nonconformities_id_seq', schema='public', data_type=sa.Integer())))
    op.create_table(
        'nonconformities',
        sa.Column('id', sa.Integer(), server_default=sa.text("nextval('public.nonconformities_id_seq'::regclass)"), nullable=False),
        sa.Column('nc_code', sa.String(length=80), nullable=False),
        sa.Column('title', sa.String(length=240), nullable=False),
        sa.Column('description', sa.Text(), nullable=False),
        sa.Column('source', sa.String(length=100), nullable=False),
        sa.Column('task_id', sa.Integer(), nullable=True),
        sa.Column('sample_id', sa.Integer(), nullable=True),
        sa.Column('report_id', sa.Integer(), nullable=True),
        sa.Column('immediate_action', sa.Text(), nullable=True),
        sa.Column('root_cause', sa.Text(), nullable=True),
        sa.Column('corrective_action', sa.Text(), nullable=True),
        sa.Column('effectiveness_check', sa.Text(), nullable=True),
        sa.Column('status', sa.String(length=30), server_default='open', nullable=False),
        sa.Column('owner_id', sa.Integer(), nullable=True),
        sa.Column('created_by', sa.Integer(), nullable=False),
        sa.Column('closed_by', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('closed_at', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('id', name='nonconformities_pkey'),
        sa.ForeignKeyConstraint(['closed_by'], ['users.id'], name='nonconformities_closed_by_fkey'),
        sa.ForeignKeyConstraint(['created_by'], ['users.id'], name='nonconformities_created_by_fkey'),
        sa.ForeignKeyConstraint(['owner_id'], ['users.id'], name='nonconformities_owner_id_fkey'),
        sa.ForeignKeyConstraint(['report_id'], ['reports.id'], name='nonconformities_report_id_fkey'),
        sa.ForeignKeyConstraint(['sample_id'], ['samples.id'], name='nonconformities_sample_id_fkey'),
        sa.ForeignKeyConstraint(['task_id'], ['test_tasks.id'], name='nonconformities_task_id_fkey'),
    )
    op.execute(sa.text('ALTER SEQUENCE public.nonconformities_id_seq OWNED BY public.nonconformities.id'))
    op.create_index('ix_audit_logs_action', 'audit_logs', ['action'], unique=False)
    op.create_index('ix_audit_logs_created_at', 'audit_logs', ['created_at'], unique=False)
    op.create_index('ix_audit_logs_entity_type', 'audit_logs', ['entity_type'], unique=False)
    op.create_index('ix_contracts_contract_code', 'contracts', ['contract_code'], unique=True)
    op.create_index('ix_contracts_customer_id', 'contracts', ['customer_id'], unique=False)
    op.create_index('ix_contracts_review_status', 'contracts', ['review_status'], unique=False)
    op.create_index('ix_controlled_documents_document_code', 'controlled_documents', ['document_code'], unique=True)
    op.create_index('ix_controlled_documents_status', 'controlled_documents', ['status'], unique=False)
    op.create_index('ix_customers_customer_code', 'customers', ['customer_code'], unique=True)
    op.create_index('ix_customers_name', 'customers', ['name'], unique=False)
    op.create_index('ix_data_corrections_raw_data_id', 'data_corrections', ['raw_data_id'], unique=False)
    op.create_index('ix_data_corrections_status', 'data_corrections', ['status'], unique=False)
    op.create_index('ix_document_retirement_requests_document', 'document_retirement_requests', ['document_id', sa.text('requested_at DESC')], unique=False)
    op.create_index('ix_document_versions_document_id', 'document_versions', ['document_id'], unique=False)
    op.create_index('ix_document_versions_status', 'document_versions', ['status'], unique=False)
    op.create_index('ix_equipment_equipment_code', 'equipment', ['equipment_code'], unique=True)
    op.create_index('ix_equipment_status', 'equipment', ['status'], unique=False)
    op.create_index('ix_nonconformities_nc_code', 'nonconformities', ['nc_code'], unique=True)
    op.create_index('ix_nonconformities_report_id', 'nonconformities', ['report_id'], unique=False)
    op.create_index('ix_nonconformities_sample_id', 'nonconformities', ['sample_id'], unique=False)
    op.create_index('ix_nonconformities_status', 'nonconformities', ['status'], unique=False)
    op.create_index('ix_nonconformities_task_id', 'nonconformities', ['task_id'], unique=False)
    op.create_index('ix_raw_data_records_recorded_at', 'raw_data_records', ['recorded_at'], unique=False)
    op.create_index('ix_raw_data_records_sample_id', 'raw_data_records', ['sample_id'], unique=False)
    op.create_index('ix_raw_data_records_task_id', 'raw_data_records', ['task_id'], unique=False)
    op.create_index('ix_reports_status', 'reports', ['status'], unique=False)
    op.create_index('ix_reports_superseded_by_report_id', 'reports', ['superseded_by_report_id'], unique=False)
    op.create_index('ix_reports_task_id', 'reports', ['task_id'], unique=False)
    op.create_index('ix_roles_key', 'roles', ['key'], unique=True)
    op.create_index('ix_sample_events_occurred_at', 'sample_events', ['occurred_at'], unique=False)
    op.create_index('ix_sample_events_sample_id', 'sample_events', ['sample_id'], unique=False)
    op.create_index('ix_samples_contract_id', 'samples', ['contract_id'], unique=False)
    op.create_index('ix_samples_customer_id', 'samples', ['customer_id'], unique=False)
    op.create_index('ix_samples_lot_number', 'samples', ['lot_number'], unique=False)
    op.create_index('ix_samples_model', 'samples', ['model'], unique=False)
    op.create_index('ix_samples_receipt_status', 'samples', ['receipt_status'], unique=False)
    op.create_index('ix_samples_sample_code', 'samples', ['sample_code'], unique=True)
    op.create_index('ix_samples_status', 'samples', ['status'], unique=False)
    op.create_index('ix_system_validation_records_validation_code', 'system_validation_records', ['validation_code'], unique=True)
    op.create_index('ix_test_tasks_sample_id', 'test_tasks', ['sample_id'], unique=False)
    op.create_index('ix_test_tasks_status', 'test_tasks', ['status'], unique=False)
    op.create_index('ix_test_tasks_task_code', 'test_tasks', ['task_code'], unique=True)
    op.create_index('ix_test_templates_template_code', 'test_templates', ['template_code'], unique=True)
    op.create_index('ix_test_templates_test_type', 'test_templates', ['test_type'], unique=False)
    op.create_index('ix_users_username', 'users', ['username'], unique=True)
    op.create_index('ix_workflow_reviews_task_id', 'workflow_reviews', ['task_id'], unique=False)
    op.create_index('uq_document_retirement_one_pending', 'document_retirement_requests', ['document_id'], unique=True, postgresql_where=sa.text("((status)::text = 'pending'::text)"))


def downgrade() -> None:
    op.drop_table('nonconformities')
    op.drop_table('data_corrections')
    op.drop_table('workflow_reviews')
    op.drop_table('reports')
    op.drop_table('raw_data_records')
    op.drop_table('test_tasks')
    op.drop_table('sample_events')
    op.drop_table('test_templates')
    op.drop_table('samples')
    op.drop_table('document_versions')
    op.drop_table('document_retirement_requests')
    op.drop_table('user_roles')
    op.drop_table('system_validation_records')
    op.drop_table('equipment')
    op.drop_table('controlled_documents')
    op.drop_table('contracts')
    op.drop_table('audit_logs')
    op.drop_table('users')
    op.drop_table('roles')
    op.drop_table('customers')
