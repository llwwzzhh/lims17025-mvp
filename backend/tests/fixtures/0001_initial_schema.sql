--
-- PostgreSQL database dump
--

\restrict DeqyXoxiVMUdDnXmWI8uZhyA8S93SyuQm19okXmRJYeVKNl9PdMIsu3QC85wXer

-- Dumped from database version 16.16 (Debian 16.16-1.pgdg13+1)
-- Dumped by pg_dump version 18.7 (Ubuntu 18.7-1.pgdg26.04+5)

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET transaction_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: alembic_version; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.alembic_version (
    version_num character varying(32) NOT NULL
);


--
-- Name: audit_logs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.audit_logs (
    id integer NOT NULL,
    actor_user_id integer,
    action character varying(100) NOT NULL,
    entity_type character varying(100) NOT NULL,
    entity_id character varying(100),
    details json NOT NULL,
    created_at timestamp with time zone NOT NULL
);


--
-- Name: audit_logs_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.audit_logs_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: audit_logs_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.audit_logs_id_seq OWNED BY public.audit_logs.id;


--
-- Name: contracts; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.contracts (
    id integer NOT NULL,
    contract_code character varying(60) NOT NULL,
    customer_id integer NOT NULL,
    scope text NOT NULL,
    method_requirements json NOT NULL,
    review_status character varying(30) NOT NULL,
    review_notes text,
    review_checklist json NOT NULL,
    reviewed_by integer,
    reviewed_at timestamp with time zone,
    created_by integer NOT NULL,
    created_at timestamp with time zone NOT NULL
);


--
-- Name: contracts_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.contracts_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: contracts_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.contracts_id_seq OWNED BY public.contracts.id;


--
-- Name: controlled_documents; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.controlled_documents (
    id integer NOT NULL,
    document_code character varying(60) NOT NULL,
    title character varying(240) NOT NULL,
    document_type character varying(40) NOT NULL,
    current_version character varying(40) NOT NULL,
    status character varying(30) NOT NULL,
    created_by integer NOT NULL,
    created_at timestamp with time zone NOT NULL
);


--
-- Name: controlled_documents_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.controlled_documents_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: controlled_documents_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.controlled_documents_id_seq OWNED BY public.controlled_documents.id;


--
-- Name: customers; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.customers (
    id integer NOT NULL,
    customer_code character varying(40) NOT NULL,
    name character varying(200) NOT NULL,
    contact_name character varying(160),
    email character varying(254),
    phone character varying(40),
    address text,
    created_at timestamp with time zone NOT NULL
);


--
-- Name: customers_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.customers_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: customers_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.customers_id_seq OWNED BY public.customers.id;


--
-- Name: data_corrections; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.data_corrections (
    id integer NOT NULL,
    raw_data_id integer NOT NULL,
    previous_values json NOT NULL,
    corrected_values json NOT NULL,
    previous_values_sha256 character varying(64),
    corrected_values_sha256 character varying(64),
    reason text NOT NULL,
    corrected_by integer NOT NULL,
    corrected_at timestamp with time zone NOT NULL,
    status character varying(20) NOT NULL,
    reviewed_by integer,
    reviewed_at timestamp with time zone,
    review_notes text
);


--
-- Name: data_corrections_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.data_corrections_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: data_corrections_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.data_corrections_id_seq OWNED BY public.data_corrections.id;


--
-- Name: document_retirement_requests; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.document_retirement_requests (
    id integer NOT NULL,
    document_id integer NOT NULL,
    reason text NOT NULL,
    replacement_document_id integer,
    requested_by integer NOT NULL,
    requested_at timestamp with time zone NOT NULL,
    status character varying(20) DEFAULT 'pending'::character varying NOT NULL,
    decided_by integer,
    decided_at timestamp with time zone,
    decision_notes text,
    CONSTRAINT ck_document_retirement_decision_pair CHECK (((((status)::text = 'pending'::text) AND (decided_by IS NULL) AND (decided_at IS NULL)) OR (((status)::text = ANY ((ARRAY['approved'::character varying, 'rejected'::character varying])::text[])) AND (decided_by IS NOT NULL) AND (decided_at IS NOT NULL)))),
    CONSTRAINT ck_document_retirement_not_self_replacement CHECK (((replacement_document_id IS NULL) OR (replacement_document_id <> document_id))),
    CONSTRAINT ck_document_retirement_request_reason CHECK ((length(btrim(reason)) >= 10)),
    CONSTRAINT ck_document_retirement_request_status CHECK (((status)::text = ANY ((ARRAY['pending'::character varying, 'approved'::character varying, 'rejected'::character varying])::text[])))
);


--
-- Name: document_retirement_requests_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.document_retirement_requests_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: document_retirement_requests_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.document_retirement_requests_id_seq OWNED BY public.document_retirement_requests.id;


--
-- Name: document_versions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.document_versions (
    id integer NOT NULL,
    document_id integer NOT NULL,
    version character varying(40) NOT NULL,
    change_summary text NOT NULL,
    file_reference character varying(500),
    status character varying(30) NOT NULL,
    approved_by integer,
    approved_at timestamp with time zone,
    created_by integer NOT NULL,
    created_at timestamp with time zone NOT NULL
);


--
-- Name: document_versions_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.document_versions_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: document_versions_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.document_versions_id_seq OWNED BY public.document_versions.id;


--
-- Name: equipment; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.equipment (
    id integer NOT NULL,
    equipment_code character varying(60) NOT NULL,
    name character varying(200) NOT NULL,
    model character varying(120),
    serial_number character varying(120),
    location character varying(200),
    status character varying(30) NOT NULL,
    calibration_due_at timestamp with time zone,
    maintenance_due_at timestamp with time zone,
    notes text,
    created_by integer NOT NULL,
    created_at timestamp with time zone NOT NULL
);


--
-- Name: equipment_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.equipment_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: equipment_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.equipment_id_seq OWNED BY public.equipment.id;


--
-- Name: nonconformities; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.nonconformities (
    id integer NOT NULL,
    nc_code character varying(80) NOT NULL,
    title character varying(240) NOT NULL,
    description text NOT NULL,
    source character varying(100) NOT NULL,
    task_id integer,
    sample_id integer,
    report_id integer,
    immediate_action text,
    root_cause text,
    corrective_action text,
    effectiveness_check text,
    status character varying(30) DEFAULT 'open'::character varying NOT NULL,
    owner_id integer,
    created_by integer NOT NULL,
    closed_by integer,
    created_at timestamp with time zone NOT NULL,
    closed_at timestamp with time zone
);


--
-- Name: nonconformities_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.nonconformities_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: nonconformities_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.nonconformities_id_seq OWNED BY public.nonconformities.id;


--
-- Name: raw_data_records; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.raw_data_records (
    id integer NOT NULL,
    task_id integer NOT NULL,
    sample_id integer NOT NULL,
    record_type character varying(60) NOT NULL,
    "values" json NOT NULL,
    source_filename character varying(255),
    source_sha256 character varying(64),
    values_sha256 character varying(64),
    recorded_by integer NOT NULL,
    recorded_at timestamp with time zone NOT NULL
);


--
-- Name: raw_data_records_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.raw_data_records_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: raw_data_records_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.raw_data_records_id_seq OWNED BY public.raw_data_records.id;


--
-- Name: reports; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.reports (
    id integer NOT NULL,
    report_code character varying(80) NOT NULL,
    task_id integer NOT NULL,
    version integer NOT NULL,
    status character varying(30) NOT NULL,
    content json NOT NULL,
    revision_reason text,
    superseded_by_report_id integer,
    created_by integer NOT NULL,
    approved_by integer,
    created_at timestamp with time zone NOT NULL,
    approved_at timestamp with time zone
);


--
-- Name: reports_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.reports_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: reports_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.reports_id_seq OWNED BY public.reports.id;


--
-- Name: roles; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.roles (
    id integer NOT NULL,
    key character varying(60) NOT NULL,
    name character varying(120) NOT NULL,
    permissions json NOT NULL
);


--
-- Name: roles_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.roles_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: roles_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.roles_id_seq OWNED BY public.roles.id;


--
-- Name: sample_events; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.sample_events (
    id integer NOT NULL,
    sample_id integer NOT NULL,
    event_type character varying(40) NOT NULL,
    location character varying(200),
    notes text,
    actor_user_id integer NOT NULL,
    occurred_at timestamp with time zone NOT NULL
);


--
-- Name: sample_events_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.sample_events_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: sample_events_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.sample_events_id_seq OWNED BY public.sample_events.id;


--
-- Name: samples; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.samples (
    id integer NOT NULL,
    sample_code character varying(80) NOT NULL,
    customer_id integer NOT NULL,
    contract_id integer NOT NULL,
    manufacturer character varying(200),
    model character varying(200) NOT NULL,
    lot_number character varying(120),
    serial_number character varying(120),
    quantity integer NOT NULL,
    condition_on_receipt text,
    receipt_status character varying(30) NOT NULL,
    current_location character varying(200),
    status character varying(30) NOT NULL,
    received_at timestamp with time zone NOT NULL,
    created_by integer NOT NULL
);


--
-- Name: samples_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.samples_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: samples_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.samples_id_seq OWNED BY public.samples.id;


--
-- Name: system_validation_records; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.system_validation_records (
    id integer NOT NULL,
    validation_code character varying(80) NOT NULL,
    system_version character varying(80) NOT NULL,
    scope text NOT NULL,
    test_summary text NOT NULL,
    outcome character varying(30) NOT NULL,
    evidence_reference character varying(500),
    performed_by integer NOT NULL,
    approved_by integer,
    performed_at timestamp with time zone NOT NULL,
    approved_at timestamp with time zone
);


--
-- Name: system_validation_records_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.system_validation_records_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: system_validation_records_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.system_validation_records_id_seq OWNED BY public.system_validation_records.id;


--
-- Name: test_tasks; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.test_tasks (
    id integer NOT NULL,
    task_code character varying(60) NOT NULL,
    sample_id integer NOT NULL,
    template_id integer NOT NULL,
    equipment_id integer,
    method_version character varying(40),
    status character varying(30) DEFAULT 'planned'::character varying NOT NULL,
    assigned_to integer,
    created_by integer NOT NULL,
    started_at timestamp with time zone,
    completed_at timestamp with time zone,
    notes text,
    created_at timestamp with time zone NOT NULL
);


--
-- Name: test_tasks_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.test_tasks_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: test_tasks_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.test_tasks_id_seq OWNED BY public.test_tasks.id;


--
-- Name: test_templates; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.test_templates (
    id integer NOT NULL,
    template_code character varying(60) NOT NULL,
    name character varying(200) NOT NULL,
    test_type character varying(100) NOT NULL,
    method_document_id integer,
    method_version character varying(40),
    parameters json NOT NULL,
    acceptance_criteria json NOT NULL,
    is_active boolean NOT NULL,
    created_by integer NOT NULL,
    created_at timestamp with time zone NOT NULL
);


--
-- Name: test_templates_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.test_templates_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: test_templates_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.test_templates_id_seq OWNED BY public.test_templates.id;


--
-- Name: user_roles; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.user_roles (
    user_id integer NOT NULL,
    role_id integer NOT NULL
);


--
-- Name: users; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.users (
    id integer NOT NULL,
    username character varying(80) NOT NULL,
    full_name character varying(160) NOT NULL,
    password_hash character varying(255) NOT NULL,
    is_active boolean NOT NULL,
    created_at timestamp with time zone NOT NULL
);


--
-- Name: users_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.users_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: users_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.users_id_seq OWNED BY public.users.id;


--
-- Name: workflow_reviews; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.workflow_reviews (
    id integer NOT NULL,
    task_id integer NOT NULL,
    stage character varying(30) NOT NULL,
    decision character varying(30) NOT NULL,
    comments text,
    reviewer_id integer NOT NULL,
    reviewed_at timestamp with time zone NOT NULL
);


--
-- Name: workflow_reviews_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.workflow_reviews_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: workflow_reviews_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.workflow_reviews_id_seq OWNED BY public.workflow_reviews.id;


--
-- Name: audit_logs id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.audit_logs ALTER COLUMN id SET DEFAULT nextval('public.audit_logs_id_seq'::regclass);


--
-- Name: contracts id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.contracts ALTER COLUMN id SET DEFAULT nextval('public.contracts_id_seq'::regclass);


--
-- Name: controlled_documents id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.controlled_documents ALTER COLUMN id SET DEFAULT nextval('public.controlled_documents_id_seq'::regclass);


--
-- Name: customers id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.customers ALTER COLUMN id SET DEFAULT nextval('public.customers_id_seq'::regclass);


--
-- Name: data_corrections id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.data_corrections ALTER COLUMN id SET DEFAULT nextval('public.data_corrections_id_seq'::regclass);


--
-- Name: document_retirement_requests id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.document_retirement_requests ALTER COLUMN id SET DEFAULT nextval('public.document_retirement_requests_id_seq'::regclass);


--
-- Name: document_versions id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.document_versions ALTER COLUMN id SET DEFAULT nextval('public.document_versions_id_seq'::regclass);


--
-- Name: equipment id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.equipment ALTER COLUMN id SET DEFAULT nextval('public.equipment_id_seq'::regclass);


--
-- Name: nonconformities id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.nonconformities ALTER COLUMN id SET DEFAULT nextval('public.nonconformities_id_seq'::regclass);


--
-- Name: raw_data_records id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.raw_data_records ALTER COLUMN id SET DEFAULT nextval('public.raw_data_records_id_seq'::regclass);


--
-- Name: reports id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.reports ALTER COLUMN id SET DEFAULT nextval('public.reports_id_seq'::regclass);


--
-- Name: roles id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.roles ALTER COLUMN id SET DEFAULT nextval('public.roles_id_seq'::regclass);


--
-- Name: sample_events id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sample_events ALTER COLUMN id SET DEFAULT nextval('public.sample_events_id_seq'::regclass);


--
-- Name: samples id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.samples ALTER COLUMN id SET DEFAULT nextval('public.samples_id_seq'::regclass);


--
-- Name: system_validation_records id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.system_validation_records ALTER COLUMN id SET DEFAULT nextval('public.system_validation_records_id_seq'::regclass);


--
-- Name: test_tasks id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.test_tasks ALTER COLUMN id SET DEFAULT nextval('public.test_tasks_id_seq'::regclass);


--
-- Name: test_templates id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.test_templates ALTER COLUMN id SET DEFAULT nextval('public.test_templates_id_seq'::regclass);


--
-- Name: users id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users ALTER COLUMN id SET DEFAULT nextval('public.users_id_seq'::regclass);


--
-- Name: workflow_reviews id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.workflow_reviews ALTER COLUMN id SET DEFAULT nextval('public.workflow_reviews_id_seq'::regclass);


--
-- Name: alembic_version alembic_version_pkc; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.alembic_version
    ADD CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num);


--
-- Name: audit_logs audit_logs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.audit_logs
    ADD CONSTRAINT audit_logs_pkey PRIMARY KEY (id);


--
-- Name: contracts contracts_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.contracts
    ADD CONSTRAINT contracts_pkey PRIMARY KEY (id);


--
-- Name: controlled_documents controlled_documents_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.controlled_documents
    ADD CONSTRAINT controlled_documents_pkey PRIMARY KEY (id);


--
-- Name: customers customers_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.customers
    ADD CONSTRAINT customers_pkey PRIMARY KEY (id);


--
-- Name: data_corrections data_corrections_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.data_corrections
    ADD CONSTRAINT data_corrections_pkey PRIMARY KEY (id);


--
-- Name: document_retirement_requests document_retirement_requests_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.document_retirement_requests
    ADD CONSTRAINT document_retirement_requests_pkey PRIMARY KEY (id);


--
-- Name: document_versions document_versions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.document_versions
    ADD CONSTRAINT document_versions_pkey PRIMARY KEY (id);


--
-- Name: equipment equipment_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.equipment
    ADD CONSTRAINT equipment_pkey PRIMARY KEY (id);


--
-- Name: nonconformities nonconformities_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.nonconformities
    ADD CONSTRAINT nonconformities_pkey PRIMARY KEY (id);


--
-- Name: raw_data_records raw_data_records_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.raw_data_records
    ADD CONSTRAINT raw_data_records_pkey PRIMARY KEY (id);


--
-- Name: reports reports_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.reports
    ADD CONSTRAINT reports_pkey PRIMARY KEY (id);


--
-- Name: roles roles_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.roles
    ADD CONSTRAINT roles_pkey PRIMARY KEY (id);


--
-- Name: sample_events sample_events_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sample_events
    ADD CONSTRAINT sample_events_pkey PRIMARY KEY (id);


--
-- Name: samples samples_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.samples
    ADD CONSTRAINT samples_pkey PRIMARY KEY (id);


--
-- Name: system_validation_records system_validation_records_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.system_validation_records
    ADD CONSTRAINT system_validation_records_pkey PRIMARY KEY (id);


--
-- Name: test_tasks test_tasks_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.test_tasks
    ADD CONSTRAINT test_tasks_pkey PRIMARY KEY (id);


--
-- Name: test_templates test_templates_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.test_templates
    ADD CONSTRAINT test_templates_pkey PRIMARY KEY (id);


--
-- Name: document_versions uq_document_versions_document_version; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.document_versions
    ADD CONSTRAINT uq_document_versions_document_version UNIQUE (document_id, version);


--
-- Name: reports uq_reports_report_code_version; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.reports
    ADD CONSTRAINT uq_reports_report_code_version UNIQUE (report_code, version);


--
-- Name: user_roles user_roles_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_roles
    ADD CONSTRAINT user_roles_pkey PRIMARY KEY (user_id, role_id);


--
-- Name: users users_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_pkey PRIMARY KEY (id);


--
-- Name: workflow_reviews workflow_reviews_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.workflow_reviews
    ADD CONSTRAINT workflow_reviews_pkey PRIMARY KEY (id);


--
-- Name: ix_audit_logs_action; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_audit_logs_action ON public.audit_logs USING btree (action);


--
-- Name: ix_audit_logs_created_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_audit_logs_created_at ON public.audit_logs USING btree (created_at);


--
-- Name: ix_audit_logs_entity_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_audit_logs_entity_type ON public.audit_logs USING btree (entity_type);


--
-- Name: ix_contracts_contract_code; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_contracts_contract_code ON public.contracts USING btree (contract_code);


--
-- Name: ix_contracts_customer_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_contracts_customer_id ON public.contracts USING btree (customer_id);


--
-- Name: ix_contracts_review_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_contracts_review_status ON public.contracts USING btree (review_status);


--
-- Name: ix_controlled_documents_document_code; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_controlled_documents_document_code ON public.controlled_documents USING btree (document_code);


--
-- Name: ix_controlled_documents_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_controlled_documents_status ON public.controlled_documents USING btree (status);


--
-- Name: ix_customers_customer_code; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_customers_customer_code ON public.customers USING btree (customer_code);


--
-- Name: ix_customers_name; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_customers_name ON public.customers USING btree (name);


--
-- Name: ix_data_corrections_raw_data_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_data_corrections_raw_data_id ON public.data_corrections USING btree (raw_data_id);


--
-- Name: ix_data_corrections_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_data_corrections_status ON public.data_corrections USING btree (status);


--
-- Name: ix_document_retirement_requests_document; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_document_retirement_requests_document ON public.document_retirement_requests USING btree (document_id, requested_at DESC);


--
-- Name: ix_document_versions_document_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_document_versions_document_id ON public.document_versions USING btree (document_id);


--
-- Name: ix_document_versions_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_document_versions_status ON public.document_versions USING btree (status);


--
-- Name: ix_equipment_equipment_code; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_equipment_equipment_code ON public.equipment USING btree (equipment_code);


--
-- Name: ix_equipment_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_equipment_status ON public.equipment USING btree (status);


--
-- Name: ix_nonconformities_nc_code; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_nonconformities_nc_code ON public.nonconformities USING btree (nc_code);


--
-- Name: ix_nonconformities_report_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_nonconformities_report_id ON public.nonconformities USING btree (report_id);


--
-- Name: ix_nonconformities_sample_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_nonconformities_sample_id ON public.nonconformities USING btree (sample_id);


--
-- Name: ix_nonconformities_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_nonconformities_status ON public.nonconformities USING btree (status);


--
-- Name: ix_nonconformities_task_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_nonconformities_task_id ON public.nonconformities USING btree (task_id);


--
-- Name: ix_raw_data_records_recorded_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_raw_data_records_recorded_at ON public.raw_data_records USING btree (recorded_at);


--
-- Name: ix_raw_data_records_sample_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_raw_data_records_sample_id ON public.raw_data_records USING btree (sample_id);


--
-- Name: ix_raw_data_records_task_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_raw_data_records_task_id ON public.raw_data_records USING btree (task_id);


--
-- Name: ix_reports_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_reports_status ON public.reports USING btree (status);


--
-- Name: ix_reports_superseded_by_report_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_reports_superseded_by_report_id ON public.reports USING btree (superseded_by_report_id);


--
-- Name: ix_reports_task_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_reports_task_id ON public.reports USING btree (task_id);


--
-- Name: ix_roles_key; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_roles_key ON public.roles USING btree (key);


--
-- Name: ix_sample_events_occurred_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_sample_events_occurred_at ON public.sample_events USING btree (occurred_at);


--
-- Name: ix_sample_events_sample_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_sample_events_sample_id ON public.sample_events USING btree (sample_id);


--
-- Name: ix_samples_contract_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_samples_contract_id ON public.samples USING btree (contract_id);


--
-- Name: ix_samples_customer_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_samples_customer_id ON public.samples USING btree (customer_id);


--
-- Name: ix_samples_lot_number; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_samples_lot_number ON public.samples USING btree (lot_number);


--
-- Name: ix_samples_model; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_samples_model ON public.samples USING btree (model);


--
-- Name: ix_samples_receipt_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_samples_receipt_status ON public.samples USING btree (receipt_status);


--
-- Name: ix_samples_sample_code; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_samples_sample_code ON public.samples USING btree (sample_code);


--
-- Name: ix_samples_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_samples_status ON public.samples USING btree (status);


--
-- Name: ix_system_validation_records_validation_code; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_system_validation_records_validation_code ON public.system_validation_records USING btree (validation_code);


--
-- Name: ix_test_tasks_sample_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_test_tasks_sample_id ON public.test_tasks USING btree (sample_id);


--
-- Name: ix_test_tasks_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_test_tasks_status ON public.test_tasks USING btree (status);


--
-- Name: ix_test_tasks_task_code; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_test_tasks_task_code ON public.test_tasks USING btree (task_code);


--
-- Name: ix_test_templates_template_code; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_test_templates_template_code ON public.test_templates USING btree (template_code);


--
-- Name: ix_test_templates_test_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_test_templates_test_type ON public.test_templates USING btree (test_type);


--
-- Name: ix_users_username; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_users_username ON public.users USING btree (username);


--
-- Name: ix_workflow_reviews_task_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_workflow_reviews_task_id ON public.workflow_reviews USING btree (task_id);


--
-- Name: uq_document_retirement_one_pending; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_document_retirement_one_pending ON public.document_retirement_requests USING btree (document_id) WHERE ((status)::text = 'pending'::text);


--
-- Name: audit_logs audit_logs_actor_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.audit_logs
    ADD CONSTRAINT audit_logs_actor_user_id_fkey FOREIGN KEY (actor_user_id) REFERENCES public.users(id) ON DELETE RESTRICT;


--
-- Name: contracts contracts_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.contracts
    ADD CONSTRAINT contracts_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id);


--
-- Name: contracts contracts_customer_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.contracts
    ADD CONSTRAINT contracts_customer_id_fkey FOREIGN KEY (customer_id) REFERENCES public.customers(id);


--
-- Name: contracts contracts_reviewed_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.contracts
    ADD CONSTRAINT contracts_reviewed_by_fkey FOREIGN KEY (reviewed_by) REFERENCES public.users(id);


--
-- Name: controlled_documents controlled_documents_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.controlled_documents
    ADD CONSTRAINT controlled_documents_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id);


--
-- Name: data_corrections data_corrections_corrected_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.data_corrections
    ADD CONSTRAINT data_corrections_corrected_by_fkey FOREIGN KEY (corrected_by) REFERENCES public.users(id);


--
-- Name: data_corrections data_corrections_raw_data_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.data_corrections
    ADD CONSTRAINT data_corrections_raw_data_id_fkey FOREIGN KEY (raw_data_id) REFERENCES public.raw_data_records(id);


--
-- Name: data_corrections data_corrections_reviewed_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.data_corrections
    ADD CONSTRAINT data_corrections_reviewed_by_fkey FOREIGN KEY (reviewed_by) REFERENCES public.users(id);


--
-- Name: document_retirement_requests document_retirement_requests_decided_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.document_retirement_requests
    ADD CONSTRAINT document_retirement_requests_decided_by_fkey FOREIGN KEY (decided_by) REFERENCES public.users(id) ON DELETE RESTRICT;


--
-- Name: document_retirement_requests document_retirement_requests_document_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.document_retirement_requests
    ADD CONSTRAINT document_retirement_requests_document_id_fkey FOREIGN KEY (document_id) REFERENCES public.controlled_documents(id) ON DELETE RESTRICT;


--
-- Name: document_retirement_requests document_retirement_requests_replacement_document_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.document_retirement_requests
    ADD CONSTRAINT document_retirement_requests_replacement_document_id_fkey FOREIGN KEY (replacement_document_id) REFERENCES public.controlled_documents(id) ON DELETE RESTRICT;


--
-- Name: document_retirement_requests document_retirement_requests_requested_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.document_retirement_requests
    ADD CONSTRAINT document_retirement_requests_requested_by_fkey FOREIGN KEY (requested_by) REFERENCES public.users(id) ON DELETE RESTRICT;


--
-- Name: document_versions document_versions_approved_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.document_versions
    ADD CONSTRAINT document_versions_approved_by_fkey FOREIGN KEY (approved_by) REFERENCES public.users(id);


--
-- Name: document_versions document_versions_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.document_versions
    ADD CONSTRAINT document_versions_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id);


--
-- Name: document_versions document_versions_document_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.document_versions
    ADD CONSTRAINT document_versions_document_id_fkey FOREIGN KEY (document_id) REFERENCES public.controlled_documents(id) ON DELETE RESTRICT;


--
-- Name: equipment equipment_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.equipment
    ADD CONSTRAINT equipment_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id);


--
-- Name: nonconformities nonconformities_closed_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.nonconformities
    ADD CONSTRAINT nonconformities_closed_by_fkey FOREIGN KEY (closed_by) REFERENCES public.users(id);


--
-- Name: nonconformities nonconformities_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.nonconformities
    ADD CONSTRAINT nonconformities_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id);


--
-- Name: nonconformities nonconformities_owner_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.nonconformities
    ADD CONSTRAINT nonconformities_owner_id_fkey FOREIGN KEY (owner_id) REFERENCES public.users(id);


--
-- Name: nonconformities nonconformities_report_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.nonconformities
    ADD CONSTRAINT nonconformities_report_id_fkey FOREIGN KEY (report_id) REFERENCES public.reports(id);


--
-- Name: nonconformities nonconformities_sample_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.nonconformities
    ADD CONSTRAINT nonconformities_sample_id_fkey FOREIGN KEY (sample_id) REFERENCES public.samples(id);


--
-- Name: nonconformities nonconformities_task_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.nonconformities
    ADD CONSTRAINT nonconformities_task_id_fkey FOREIGN KEY (task_id) REFERENCES public.test_tasks(id);


--
-- Name: raw_data_records raw_data_records_recorded_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.raw_data_records
    ADD CONSTRAINT raw_data_records_recorded_by_fkey FOREIGN KEY (recorded_by) REFERENCES public.users(id);


--
-- Name: raw_data_records raw_data_records_sample_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.raw_data_records
    ADD CONSTRAINT raw_data_records_sample_id_fkey FOREIGN KEY (sample_id) REFERENCES public.samples(id);


--
-- Name: raw_data_records raw_data_records_task_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.raw_data_records
    ADD CONSTRAINT raw_data_records_task_id_fkey FOREIGN KEY (task_id) REFERENCES public.test_tasks(id);


--
-- Name: reports reports_approved_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.reports
    ADD CONSTRAINT reports_approved_by_fkey FOREIGN KEY (approved_by) REFERENCES public.users(id);


--
-- Name: reports reports_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.reports
    ADD CONSTRAINT reports_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id);


--
-- Name: reports reports_superseded_by_report_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.reports
    ADD CONSTRAINT reports_superseded_by_report_id_fkey FOREIGN KEY (superseded_by_report_id) REFERENCES public.reports(id) ON DELETE RESTRICT;


--
-- Name: reports reports_task_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.reports
    ADD CONSTRAINT reports_task_id_fkey FOREIGN KEY (task_id) REFERENCES public.test_tasks(id);


--
-- Name: sample_events sample_events_actor_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sample_events
    ADD CONSTRAINT sample_events_actor_user_id_fkey FOREIGN KEY (actor_user_id) REFERENCES public.users(id);


--
-- Name: sample_events sample_events_sample_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sample_events
    ADD CONSTRAINT sample_events_sample_id_fkey FOREIGN KEY (sample_id) REFERENCES public.samples(id) ON DELETE RESTRICT;


--
-- Name: samples samples_contract_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.samples
    ADD CONSTRAINT samples_contract_id_fkey FOREIGN KEY (contract_id) REFERENCES public.contracts(id);


--
-- Name: samples samples_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.samples
    ADD CONSTRAINT samples_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id);


--
-- Name: samples samples_customer_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.samples
    ADD CONSTRAINT samples_customer_id_fkey FOREIGN KEY (customer_id) REFERENCES public.customers(id);


--
-- Name: system_validation_records system_validation_records_approved_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.system_validation_records
    ADD CONSTRAINT system_validation_records_approved_by_fkey FOREIGN KEY (approved_by) REFERENCES public.users(id);


--
-- Name: system_validation_records system_validation_records_performed_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.system_validation_records
    ADD CONSTRAINT system_validation_records_performed_by_fkey FOREIGN KEY (performed_by) REFERENCES public.users(id);


--
-- Name: test_tasks test_tasks_assigned_to_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.test_tasks
    ADD CONSTRAINT test_tasks_assigned_to_fkey FOREIGN KEY (assigned_to) REFERENCES public.users(id);


--
-- Name: test_tasks test_tasks_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.test_tasks
    ADD CONSTRAINT test_tasks_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id);


--
-- Name: test_tasks test_tasks_equipment_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.test_tasks
    ADD CONSTRAINT test_tasks_equipment_id_fkey FOREIGN KEY (equipment_id) REFERENCES public.equipment(id);


--
-- Name: test_tasks test_tasks_sample_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.test_tasks
    ADD CONSTRAINT test_tasks_sample_id_fkey FOREIGN KEY (sample_id) REFERENCES public.samples(id);


--
-- Name: test_tasks test_tasks_template_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.test_tasks
    ADD CONSTRAINT test_tasks_template_id_fkey FOREIGN KEY (template_id) REFERENCES public.test_templates(id);


--
-- Name: test_templates test_templates_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.test_templates
    ADD CONSTRAINT test_templates_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id);


--
-- Name: test_templates test_templates_method_document_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.test_templates
    ADD CONSTRAINT test_templates_method_document_id_fkey FOREIGN KEY (method_document_id) REFERENCES public.controlled_documents(id);


--
-- Name: user_roles user_roles_role_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_roles
    ADD CONSTRAINT user_roles_role_id_fkey FOREIGN KEY (role_id) REFERENCES public.roles(id) ON DELETE CASCADE;


--
-- Name: user_roles user_roles_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_roles
    ADD CONSTRAINT user_roles_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;


--
-- Name: workflow_reviews workflow_reviews_reviewer_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.workflow_reviews
    ADD CONSTRAINT workflow_reviews_reviewer_id_fkey FOREIGN KEY (reviewer_id) REFERENCES public.users(id);


--
-- Name: workflow_reviews workflow_reviews_task_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.workflow_reviews
    ADD CONSTRAINT workflow_reviews_task_id_fkey FOREIGN KEY (task_id) REFERENCES public.test_tasks(id);


--
-- PostgreSQL database dump complete
--

\unrestrict DeqyXoxiVMUdDnXmWI8uZhyA8S93SyuQm19okXmRJYeVKNl9PdMIsu3QC85wXer

