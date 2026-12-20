# LIMS MVP backend — development status

Run from the repository root:

```bash
docker compose up --build
```

OpenAPI: http://localhost:8000/docs

Create an administrator using `docker compose exec api python -m app.bootstrap_admin`, obtain a token from `POST /api/auth/token`, then authorize in Swagger with `Bearer <token>`.

## API groups currently available

- Identity: `/api/auth/*`, `/api/users`
- Customers/contracts: `/api/customers`, `/api/contracts`
- Samples and custody events: `/api/samples`
- Controlled documents and versions: `/api/documents`
- Equipment: `/api/equipment`
- Test templates/tasks: `/api/test-templates`, `/api/tasks`
- Raw data and correction history: `/api/raw-data`
- Technical reviews and reports: `/api/tasks/{id}/reviews`, `/api/reports`
- Nonconformities: `/api/nonconformities`
- System validation records: `/api/system-validations`
- Audit query: `/api/audit-logs`
- IC products/lots/test programs/runs: `/api/ic/*`
- Reliability, electrical characterization, package inspection and FA: `/api/ic/quality/*`
- Optocoupler product specifications and manual unit-level tests: `/api/ic/optocouplers/*`

Raw measurement records are retained as submitted. Corrections are stored as separate records with the previous values and reason; the API does not overwrite the original record. Approved reports are revised by creating a new version. Audit rows are application-level records and are not tamper-proof against database administrators.

## Known limitations

This is a development MVP, not production-ready or validated software. CI verifies an empty PostgreSQL upgrade to head, downgrade to base, re-upgrade, and a disposable database-plus-attachment backup/restore with sentinel records. The initial migration is still a metadata-derived bootstrap rather than a fully frozen explicit schema snapshot, and upgrade compatibility with a database created by an earlier MVP release has not been demonstrated. Full end-to-end validation with representative laboratory records, production-data restore drills, security hardening and penetration testing, report rendering on intended devices/printers, and complete intended-use validation remain necessary. The first release must be validated for the laboratory's intended use before it is relied on for controlled records. A backup endpoint is intentionally not exposed through the application; database backups should be performed by an authorized infrastructure operator with protected storage and periodic restoration tests.

## Optocoupler workflow

- Create the IC product and lot through `/api/ic/products` and `/api/ic/lots`.
- Create an immutable product specification revision with `PUT /api/ic/optocouplers/{product_id}/specification`. A product may have multiple revisions; reusing an existing revision identifier returns HTTP 409. Configure approved test limits in `acceptance_limits`, keyed by parameter code, with `unit` and `lower` and/or `upper` values.
- Newly created revisions start in `draft` state. A quality manager with `ic.specifications.approve` approves via `POST /api/ic/optocouplers/{product_id}/specification/{revision}/approve`; approving a new revision supersedes the previously approved revision.
- List revisions at `GET /api/ic/optocouplers/{product_id}/specifications`; the singular `/specification` endpoint returns the latest revision.
- Record an individual measurement at `POST /api/ic/optocouplers/test-records`. Only an approved specification revision can be referenced. The request must identify the exact `specification_revision`, controlled method and method version. Acceptance limits are loaded from that immutable revision; callers cannot override them in the test request.
- Each measurement stores the applicable limits, specification revision, method version, equipment reference, operator and result. The verdict is calculated by the API against the stored limits.

Only enter acceptance criteria approved for the specific product, customer and controlled test method. The application does not supply normative test conditions or substitute for laboratory technical review.
