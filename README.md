# LIMS 17025 — v1.0.0

> 首个正式软件版本。正式版本发布不代表生产部署或 ISO/IEC 17025 预期用途验证已经完成；实际实验室方法确认、校准、人员能力授权、培训、质量批准及现场验收仍须由实验室执行并留存证据。

# Repository development

## Intended laboratory operating model

This repository is being developed as a **standalone independent testing laboratory LIMS** for customer-submitted semiconductor and optocoupler samples. The laboratory owns its customer and contract review, sample receipt and custody, controlled methods, equipment and calibration, personnel authorization, test records, technical review, impartiality/confidentiality controls, nonconformity handling, and report approval. It is not a factory production-control system: no MES/ERP integration, manufacturing-line control, shipment authorization, or customer production-lot disposition is implied. Product and lot identifiers are used only where needed to preserve sample and test traceability inside the laboratory.

The optocoupler modules support the laboratory's actual measurement work (including CTR and its test conditions, electrical, reliability, package inspection, and FA). They must be configured from the applicable customer requirements and approved controlled methods; the software does not invent test limits or claim ISO/IEC 17025 or CNAS accreditation.

### Customer-data access boundary

This is a single internal laboratory deployment, not a multi-tenant customer portal. Internal users with the relevant LIMS permissions can work across the laboratory's customer records; customer records are not isolated by separate customer login identities. Sample registration validates that the selected contract belongs to the selected customer, and non-public API routes require explicit permissions. Do not expose this application directly to customers or use it as a multi-tenant service without implementing customer principals, customer-scoped query authorization, and corresponding isolation tests.


## Run the application

1. Copy `.env.example` to `.env`.
2. Replace `POSTGRES_PASSWORD` and `JWT_SECRET` with unique random values. Keep `.env` private; never commit it.
3. Start the services:

```bash
docker compose up --build
```

The API container applies the checked-in Alembic revision before starting FastAPI. For local backend development outside Docker, run `cd backend && alembic upgrade head` before starting Uvicorn.

Web UI: http://localhost:5173  
API docs: http://localhost:8000/docs

By default, PostgreSQL, API, and web ports bind to `127.0.0.1` only, so they are not exposed directly on external network interfaces. If a reverse proxy or remote access is intentionally required, set the corresponding `POSTGRES_BIND`, `API_BIND`, or `WEB_BIND` to an explicitly chosen interface in `.env` and protect the service with network controls and TLS. Do not expose PostgreSQL publicly.

The frontend is a React/TypeScript single-page application built into static assets and served by an unprivileged Nginx container; Nginx proxies same-origin `/api/` requests to the internal API. Use `docker compose exec api python -m app.bootstrap_admin` to create the initial administrator, then sign in through the web UI. See [production deployment and operations](docs/production-deployment-operations.md) for secret preparation, TLS ingress, health checks, release gates and recovery.

## Database migrations

- Schema creation is no longer performed implicitly by FastAPI startup.
- Use Alembic for all subsequent schema revisions; review generated SQL and test upgrades and downgrades against a disposable database before deployment.
- Revision `0001_initial_schema` is frozen as explicit Alembic operations rather than runtime SQLAlchemy `metadata.create_all()` / `drop_all()` calls. The CI workflow captures the actual PostgreSQL baseline schema, checks the frozen schema snapshot, upgrades a legacy MVP database while preserving representative records, and exercises upgrade → downgrade → re-upgrade on a separate empty disposable database.
- Back up the database before applying any migration to a real environment.

## Checks

```bash
cd frontend && npm ci && npm test && npm run build
cd ../backend && pip install -r requirements-dev.txt && python -m compileall -q app migrations && pytest -q
```

The backend suite contains unit and workflow-validation tests and is run with pytest in CI. CI upgrades an empty PostgreSQL database to head, downgrades to base, re-upgrades, and exercises a disposable database-plus-attachment backup/restore with sentinel data. Full end-to-end validation with representative laboratory data, production-data restore drills, production security hardening and penetration testing, report rendering across the intended devices/printers, and complete intended-use validation remain required. Do not treat this development MVP as a validated production LIMS.


## IC optocoupler laboratory workflow

The semiconductor modules are being tailored to optocoupler products (including transistor-output and other product families). Current domain areas include product/lot traceability, controlled test-program revisions, manual electrical characterization, reliability studies, package inspection, and failure-analysis cases.

Optocoupler-specific endpoints are exposed under `/api/ic/optocouplers`:

- `PUT /{product_id}/specification` and `GET /{product_id}/specification`: maintain the product-specific specification revision and characteristic limits.
- `POST /test-records` and `GET /test-records`: record and query unit-level measurements with equipment, method-version, personnel-authorization, and audit references.
- Supported specification-driven parameter codes include `CTR`, `VF`, `VCE_SAT`, `ICEO`, `TR`, `TF`, `CMTI`, `IR_ISO`, `CIO`, `VR_LED`, and `BVCEO`. Units must match the API parameter map. Parameters without an unambiguous built-in limit mapping must supply explicit lower/upper acceptance limits.
- Absolute maximum ratings are not automatically treated as production acceptance limits. Configure acceptance criteria from the approved product datasheet, customer specification, and controlled test method.
- Failed measurements can be linked to separately recorded retest measurements through `POST /test-records/{original_record_id}/retests`; retest history is available from `GET /test-records/{original_record_id}/retests`. The original observation remains unchanged. A retest must match product, lot, unit identifier, parameter, and unit of measure; it may use a newer approved specification revision, which remains separately visible for review.
- Every failed optocoupler measurement automatically opens a linked nonconformity record (`source=optocoupler_test`) in the shared quality workflow. Quality users record immediate containment, root cause, corrective action, and effectiveness evidence; advancing to effectiveness review requires containment and documented root cause/action, and closure requires effectiveness evidence plus an approver different from the creator.
- A failed optocoupler measurement now places the entire lot on automatic quality `hold` in the same database transaction as the immutable test record and linked nonconformity. The first hold's previous lot status, triggering NC, operator, timestamp, reason, and audit event are retained; subsequent failures do not overwrite the original hold evidence. A passing retest does not release the lot. The lot must complete the separate NC closure and independent `release-hold` authorization workflow before it can proceed to final quality release. This is an internal LIMS status gate; no external ERP/shipping system integration is claimed.
- IC lots support controlled quality hold via `POST /api/ic/lots/{lot_id}/hold`, linked to an open optocoupler nonconformity from the same lot. A held lot is blocked from new optocoupler measurements and test-run completion. Release via `POST /api/ic/lots/{lot_id}/release-hold` requires the linked nonconformity to be closed and a third, independent quality approver (different from both the nonconformity creator and closer); pre-hold lot status is restored and both actions are audited.
- Equipment calibration, intermediate checks, and maintenance are recorded as separate history entries. Failed/conditional checks and failed/limited calibration put equipment out of service; measurement and test-run APIs enforce equipment availability and current calibration/maintenance due dates on the server. Return to service is a separate audited action at `POST /api/equipment/{equipment_id}/return-to-service`: it requires the latest calibration to pass and remain valid, the latest intermediate check (if present) to pass, current calibration/maintenance due dates, and an approver different from the calibration recorder, latest check performer, and latest maintenance performer. A passing calibration alone does not silently reactivate equipment. Calibration, check, and maintenance timestamps are validated against future dates; calibration validity and next-maintenance due dates must follow their respective event dates, and required evidence text is trimmed and bounded.
- An approved optocoupler specification includes an explicit manual sampling plan (`required_test_parameters` and `required_sample_quantity`). The specification cannot be approved without acceptance limits, a non-empty required parameter set, and a positive sample quantity. Manual test completion (`POST /api/ic/optocouplers/lots/{lot_id}/complete-manual-testing`) verifies that the minimum number of distinct units each has a recorded result for every required parameter under that approved revision, then marks the lot as tested.
- The IC lot `quality-release` endpoint is a laboratory-side result/disposition gate for the tracked test lot only. It is not a factory production release, shipment authorization, or integration with a customer's manufacturing system. Only tested lots with test data, no untracked failed measurements, and no open linked nonconformities can be marked released in this LIMS; the final approver must be independent of linked issue creators and closers.
- `GET /api/ic/optocouplers/quality/issue-statistics` reports grouped failed-test, open-issue, and linked-retest counts with retest pass rate. Retest pass rate is based only on linked retest records, not initial yield.

- A failed reliability observation automatically creates a linked quality nonconformity and places its lot on quality hold in the same transaction. The nonconformity stores a direct reference to the immutable reliability observation; lot hold release and final quality-release checks include reliability-originated issues as well as optocoupler electrical failures. Migration `0013_reliability_nc_link` adds this traceability link.
- Failure-analysis closure now requires a failure mode, documented analysis method, root cause, corrective action, and at least one linked evidence reference. The case creator cannot close their own FA case; closure is recorded as a separate append-only timeline event. Investigation text is trimmed and bounded, and evidence references must be non-empty and unique.
- Optocoupler formal reports use dedicated versioned snapshots at `/api/ic/optocouplers/reports`. Report creation requires a tested or finally released lot and an approved specification revision with complete manual sampling coverage. The snapshot includes product/lot identity, specification revision and limits, per-unit observations, CTR test conditions, method document/version, equipment identifiers, linked retest references, and any reliability studies/observations and FA cases/events linked to the lot. The workflow is three-person separated: report author, technical reviewer (`reports.review`), and final approver (`reports.approve`) must be different users. Approved reports can be revised only by creating a new version with a reason; prior versions remain intact. Formal PDF export is restricted to finally approved versions at `GET /api/ic/optocouplers/reports/{report_id}/pdf` and is audit logged. A revision can be created only from the latest approved version; parallel or stale revision branches are rejected.
No ATE interface is assumed in this phase: test values are entered manually. Automated instrument/ATE file ingestion should be added only after the actual equipment vendors, file formats, and measurement workflow are confirmed.

Reliability study creation requires a non-empty, explicitly recorded stress-condition set and a traceable equipment record. The study starter, every observation recorder, and the completion operator must hold current authorization for the controlled reliability method; equipment and lot eligibility are rechecked at each stage so an out-of-service instrument or held/released lot cannot continue silently. Before use, configure controlled methods, approved product specifications, authorized personnel, and calibrated equipment. Reliability conditions and qualification criteria must be selected from the applicable customer requirements and controlled standards; the software does not prescribe test severities or durations.


### FA evidence traceability

FA cases now support append-only evidence links to approved controlled-document versions, original raw-data records, reliability observations, electrical measurements, and package-inspection records through `POST /api/ic/quality/failure-cases/{case_id}/evidence`. Retrieve links with `GET /api/ic/quality/failure-cases/{case_id}/evidence`. Each link must point to exactly one existing source record and is checked against the case product, lot, and unit where those identifiers are available. A case cannot be closed until at least one structured source-record link exists; free-text evidence references alone are not accepted for closure. This records traceability to existing LIMS records, not binary file upload, storage, malware scanning, or cryptographic file-integrity verification.


### Independent laboratory impartiality risk register

The laboratory governance API provides an auditable impartiality risk register at `/api/laboratory/impartiality-risks`. Risks capture activity scope, source, affected party, inherent likelihood/impact, existing controls, proposed actions, owner, residual assessment, and review decision. The assessor cannot independently review their own risk. A risk marked controlled must have a residual score no higher than its inherent score. This is a recordkeeping control, not an automatic determination that the laboratory is impartial; the laboratory must identify its actual risks, review them continuously, and implement the controls.


### Independent laboratory confidentiality controls

The confidentiality workflow at `/api/laboratory/confidentiality-records` records personnel confidentiality undertakings, customer confidentiality agreements, and authorized disclosures. Each entry references its signed agreement or authorization evidence, defines the information scope and effective period, and requires approval by someone other than its creator. Authorized disclosure requires a documented purpose or legal basis. The LIMS stores the evidence reference and approval trail; it does not treat the reference as the signed document itself, and the laboratory remains responsible for access control, secure document retention, and honoring applicable legal/customer confidentiality obligations.


### Independent laboratory contract acceptance review

Before a customer contract can be accepted for sample registration, the reviewer must explicitly confirm: defined test scope; available and applicable controlled method/version; currently authorized personnel; available equipment with suitable calibration/check status; defined sample quantity/condition/preparation/retention requirements; agreed conformity decision rule where applicable; addressed subcontracting and customer notification/approval where applicable; agreed turnaround and deliverables; and recorded deviations/special customer requirements. Acceptance is blocked unless every check is explicitly true. The contract creator cannot review their own contract. The checklist and decision are retained on the contract and included in the audit event. This supports laboratory contract review; it does not replace a documented technical feasibility assessment or customer communication evidence.


### Independent laboratory sample receipt and custody gate

Each registered sample receives a separate receipt inspection record. The inspection records actual received quantity, packaging and seal condition, identification match, decision, condition notes, discrepancy notes, reviewer, and time. Unconditional acceptance requires the received quantity to match the declaration, intact packaging, no broken seal, matching identification, and no unresolved discrepancy. Conditional acceptance or rejection requires a recorded discrepancy and places the sample in quarantine or rejected status. The sample registrar cannot independently inspect their own sample. Test task creation and test start both require an accepted receipt inspection. Receipt inspection records are append-only; a non-accepted sample can be re-inspected after discrepancies are addressed, while an accepted record is not overwritten.


### Sample custody transfer and handover confirmation

Accepted samples can be transferred between laboratory storage areas, preparation areas, test rooms, and other custody locations. A transfer records the source and destination, dispatch condition, sender, designated active laboratory recipient, and timestamps. The designated recipient must sign in and confirm acceptance or reject the handover with a reason. Only the designated recipient can confirm; the sender cannot confirm their own transfer. The sample's current location changes only after recipient acceptance. Pending transfers block duplicate dispatches, and row-level locking serializes dispatch/confirmation against concurrent requests. The transfer ledger and sample event/audit records preserve the handover trail. The active staff picker exposes only the minimum identity fields needed for handover.


### Sample aliquot preparation and independent review

For accepted laboratory samples, staff can create traceable aliquots with a unique aliquot code, piece quantity, intended test/retention purpose, current approved controlled preparation method and version, preparation conditions, and storage location. The parent sample row is locked while quantities are allocated; total allocated aliquot quantity cannot exceed the declared parent sample quantity. Draft aliquots reserve quantity and cannot be used until a different staff member independently approves them. Approval revalidates that the cited preparation method remains the current active controlled version and has an approved version record. Aliquot records are append-only through the API; they retain their parent sample link and preparer/reviewer identity. The current workflow models discrete IC units in pieces (pcs).


### Sample retention plans and due-date monitoring

Sample and approved aliquot retention plans record a deadline, storage location, storage conditions, responsible staff member, and documented reason/contractual basis. Plans are versioned: changes create a new draft revision, an independent reviewer approves it, and only then is the previous active revision superseded. The system rechecks that the parent sample remains accepted, the retention deadline is still in the future, and the responsible person is active. The due register lists active plans that are overdue or due within the next 30 days. The reminder is an in-system register; external notifications/scheduled delivery are not implied.


### Customer sample return and destruction

A sample or an approved aliquot can be returned to the customer or destroyed only through a controlled disposition record. Every request includes the reason and a customer authorization reference. Return requests record the recipient; destruction requests record the approved destruction method and a designated witness. Requester, approver, and completion operator are separated; the destruction witness must also be independent. Actual completion requires a receipt/destruction evidence reference. The system blocks disposition while test tasks remain open; whole-sample disposition also requires all prepared aliquots to have been separately returned or disposed. Completion updates the aliquot or sample lifecycle state and writes sample timeline and audit evidence.

## Full LIMS backup and recovery

The full backup workflow pauses API writes and captures the PostgreSQL database plus the separate attachment volume in one batch:

```bash
bash scripts/backup-lims.sh
bash scripts/verify-lims-backup.sh backups/lims-backup-<UTC时间>.manifest
```

The manifest records SHA-256 digests for both datasets and the Git revision. Verification checks both archive structures; it does not replace an isolated database-and-attachment restore drill. See [the backup and recovery procedure](docs/backup-restore.md).

## PostgreSQL backup and recovery

Create a restricted custom-format database backup and SHA-256 manifest with `bash scripts/backup-postgres.sh`; verify it with `bash scripts/verify-postgres-backup.sh <backup-file>`. Database backups do not include the separate attachment volume. Review [the backup and recovery procedure](docs/backup-restore.md) for attachment protection, isolated restore drills, and destructive-operation safeguards. No automatic production restore command is provided.

## Trial acceptance and evidence

Run the complete synthetic-only acceptance workflow only against a disposable loopback PostgreSQL database whose name contains `trial`, `e2e` or `test`:

```bash
export DATABASE_URL=postgresql+asyncpg://lims:<test-password>@127.0.0.1:5432/lims_trial_acceptance
export LIMS_TRIAL_ACCEPTANCE_ALLOW_DB_WRITE=1
bash scripts/run-trial-acceptance.sh
```

The runner checks the initial-admin bootstrap and full API workflow, then backs up the same E2E database and attachment directory, restores to a separate database, compares all table row counts and attachment SHA-256 digests, and emits JUnit, summary and phase-by-phase PASS/FAIL evidence under `artifacts/trial-acceptance/`. It refuses remote or non-test database targets. Do not run it against production.

## Phase 3 trial and migration tools

- [Windows Docker Desktop trial deployment and isolated demo data](docs/windows-trial-deployment.md)
- [Master-data Excel templates and migration guide](docs/master-data-migration-guide.md)
- [Usability and accessibility audit](docs/phase3-usability-audit.md)
- [Measured API performance baseline and capacity guidance](docs/phase3-performance-baseline.md)
- Generate Excel templates: `python scripts/generate-master-data-templates.py --output-dir templates/master-data`
- Run a synthetic CI-only performance benchmark only against a disposable loopback database; see the performance guide before enabling `LIMS_PERF_ALLOW_DB_WRITE=1`.



## Release version

The canonical software release version is recorded in `VERSION`. This repository release is `1.0.0` (Git tag `v1.0.0`). See [CHANGELOG](CHANGELOG.md) and [v1.0.0 release preparation and evidence](docs/phase3-release-preparation.md). A software release is not production deployment approval, ISO/IEC 17025 intended-use validation, or CNAS accreditation.
