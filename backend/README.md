# LIMS 17025 backend — v1.0.0

FastAPI backend for the independent semiconductor testing laboratory LIMS. The canonical release version is stored in the repository-root `VERSION` file and exposed by the API from `app.version.__version__`.

Run the full stack from the repository root:

```bash
docker compose up --build
```

OpenAPI: http://localhost:8000/docs

Create an administrator using `docker compose exec api python -m app.bootstrap_admin`, obtain a token from `POST /api/auth/token`, then authorize in Swagger with `Bearer <token>`.

## Delivered API areas

- Identity, roles, permissions and user administration.
- Customers, contract review, samples, custody, retention and disposition.
- Controlled documents, document versions, reading acknowledgement and approval.
- Equipment, calibration evidence, calibration impact and return-to-service controls.
- Test templates, tasks, raw records, corrections, reviews, reports and audit queries.
- Semiconductor/IC product and lot workflows, electrical testing, reliability, package inspection and failure analysis.
- Optocoupler specifications, unit-level testing, CSV/XLS/XLSX import, source-file traceability, retests and report lifecycle.
- Laboratory quality workflows for nonconformities, CAPA, complaints, risk, impartiality, confidentiality, personnel competence, method validation, measurement uncertainty, environmental conditions, management review and proficiency testing/interlaboratory comparisons.

## Release and validation boundary

v1.0.0 is a formal software release, not a declaration that production deployment is complete or that ISO/IEC 17025 intended-use validation has been completed. Actual controlled methods and acceptance criteria, equipment calibration, staff competence evaluation and authorization, training, quality-manager approval, real-sample field acceptance and production security configuration must still be completed and evidenced by the laboratory.

Automated acceptance uses synthetic data only. It is not evidence of actual customer-sample testing or real laboratory operation. This software release is not ISO/IEC 17025 conformity certification or CNAS accreditation.

## Technical limitations to address before controlled production use

- The initial migration remains a metadata-derived bootstrap rather than a fully frozen explicit schema snapshot.
- Upgrade compatibility with every database created by earlier MVP iterations has not been demonstrated; evaluate and rehearse any real legacy data migration separately.
- Complete intended-use validation with representative laboratory records, production-data restore drills, security hardening and penetration testing, and report rendering on the actual device/printer matrix remain necessary.
- Audit rows are application-level records and are not tamper-proof against database administrators.
- A backup endpoint is intentionally not exposed through the application; backups should be run by an authorized infrastructure operator with protected storage and periodic witnessed restoration.

## Optocoupler workflow

- Create the IC product and lot through `/api/ic/products` and `/api/ic/lots`.
- Create an immutable product specification revision with `PUT /api/ic/optocouplers/{product_id}/specification`. Configure approved test limits in `acceptance_limits`, keyed by parameter code, with `unit` and `lower` and/or `upper` values.
- Newly created revisions start in `draft` state. A quality manager with `ic.specifications.approve` approves via `POST /api/ic/optocouplers/{product_id}/specification/{revision}/approve`; approving a new revision supersedes the previously approved revision.
- List revisions at `GET /api/ic/optocouplers/{product_id}/specifications`; the singular `/specification` endpoint returns the latest revision.
- Record an individual measurement at `POST /api/ic/optocouplers/test-records`. Only an approved specification revision can be referenced. The request must identify the exact `specification_revision`, controlled method and method version.
- Each measurement stores the applicable limits, specification revision, method version, equipment reference, operator and result. The verdict is calculated by the API against the stored limits.

Only enter acceptance criteria approved for the specific product, customer and controlled test method. The application does not supply normative test conditions or substitute for laboratory technical review.
