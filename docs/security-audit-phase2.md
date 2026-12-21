# Security and dependency audit record — Phase 2

**Review type:** repository and CI-based security review. This is not an independent penetration test or certification assessment.  
**Reviewed branch:** feature/enterprise-lims-iso17025  
**Initial review baseline:** 0cae5fd7ac9a7c3dd3d79d5add1e7c450244c638  
**Latest review scope:** dependency audit workflow, authentication/authorization, file import handling, Nginx ingress, deployment and backup scripts.

## 1. Dependency findings and remediation

The first CI audit run reported known vulnerabilities in four Python packages and three frontend findings (one moderate and two critical). The findings were not suppressed.

### Backend
- python-multipart 0.0.20: PYSEC-2026-1852, PYSEC-2026-3036, PYSEC-2026-3037, PYSEC-2026-3038, PYSEC-2026-3039 and PYSEC-2026-3040; updated to 0.0.31.
- PyJWT 2.10.1: PYSEC-2026-120, PYSEC-2025-183, PYSEC-2026-175 through PYSEC-2026-179, PYSEC-2026-4140/4141/4144/4145/4147/4148/4149/4152/4183 and GHSA-pxh4-856f-4h89; updated to 2.15.0.
- pytest 8.3.5: PYSEC-2026-1845; updated to 9.1.0.
- Starlette 0.46.2 (transitive): multiple PYSEC-2026 advisories; updated through FastAPI 0.168.3 dependency resolution to Starlette 1.11.2 in the container build.

The follow-up pip-audit run on the updated dependency set reported: “No known vulnerabilities found”. Backend unit tests, migrations and independent laboratory E2E passed on the dependency-updated branch.

### Frontend
- Vitest 3.1.3 pulled vulnerable @vitest/mocker and tinypool versions.
- GHSA-82fw-gwwq-j7x9 and GHSA-qxg6-89mg-rqv8 affected @vitest/mocker.
- GHSA-5gmw-xhrv-c9v3 and GHSA-85c8-ppgw-ccpr affected tinypool (critical severity).
- Vitest upgraded to 5.1.2. Follow-up npm audit completed without high/critical findings; frontend tests and production build passed.

CI now runs pip-audit against backend/requirements-dev.txt and npm audit at high severity after dependency installation. Dependabot weekly update configuration is included for pip, npm and GitHub Actions.

**Reproducibility note:** frontend/package-lock.json is not currently committed. npm install creates a lockfile during CI, so the audit/build resolves current compatible package versions at run time rather than using a repository-pinned lockfile. A reviewed lockfile should be committed before a strictly reproducible production build is declared.

## 2. Authentication and authorization review

Reviewed:
- backend/app/core/security.py
- backend/app/api/identity.py
- backend/app/main.py
- backend/tests/test_api_authorization_coverage.py

Observed controls:
- Password hashing uses pwdlib's recommended password hashing configuration (Argon2 in the current dependency set).
- JWT decoding pins the configured algorithm; token subject is parsed and user activity is checked on every authenticated request.
- Access token lifetime is configurable and defaults to 30 minutes.
- Role permissions are loaded from database-backed roles and checked by require_permission.
- The current-user endpoint requires current_user authentication.
- The initial authorization coverage test was incompatible with FastAPI's nested router tree after dependency upgrade and could omit included routes. It was corrected to recursively traverse included routers and explicitly assert authentication on the current-user endpoint.
- Authentication token ingress now has an Nginx request-rate limit (5 requests/minute with a burst of 5 and HTTP 429 when exceeded).

Deployment limitation:
- Rate limiting is enforced only when authentication traffic passes through the frontend Nginx ingress. If an upstream proxy is used, ensure the request path is routed through this ingress. The limit uses the immediate peer address; configure real-client-IP handling only for explicitly trusted proxy CIDRs. Do not trust arbitrary forwarded headers.
- There is no independent external identity provider or server-side refresh-token/session revocation store in this release. User deactivation prevents future authenticated requests; token lifetime bounds already-issued access tokens. If the organization requires immediate token revocation, MFA, SSO or account lockout policy, implement and validate those controls before release.

## 3. File upload and import review

Reviewed the optocoupler test-system import path and parser:
- Upload requires the execute permission and explicit sample/product/equipment/method/specification context.
- Upload reads at most MAX_FILE_SIZE + 1 and rejects empty or oversized files; the user-facing maximum is 20 MiB.
- Allowed formats are CSV, XLSX and XLS; filename is reduced to a basename and CR/LF/quote characters are sanitized for header use.
- XLSX ZIP preflight rejects excessive entries (more than 2,000), encrypted members, expanded size above 100 MiB, expansion ratios above 200, duplicate member names, unsafe paths and missing workbook parts.
- CSV/XLSX/XLS parsing applies row, column and cell-text bounds; malformed files fail closed.
- Import preview validates master-data references, method/specification association, row mappings, retest lineage and duplicate source-file hash before committing.
- Original file bytes, SHA-256, filename, mapping snapshot, source rows and row numbers are retained for traceability.

Residual checks:
- Validate the effective reverse-proxy body-size and timeout configuration in the deployed topology.
- Run an independent malicious-file and fuzzing campaign against the exact production dependency set.
- Confirm that every download endpoint uses safe content-disposition and does not treat user-supplied filenames as filesystem paths.
- Review all attachment categories and permissions against the organization's confidentiality matrix.

## 4. Injection and object-level authorization review

- Main business data access uses SQLAlchemy ORM queries and bound parameters in reviewed paths.
- XLSX member paths are checked before parsing; imported cell contents are treated as data, not trusted markup.
- File download storage keys are constrained to basenames and resolved under the configured storage root in reviewed controlled-document paths.
- Existing authorization and E2E suites cover role separation, denied audit access, CAPA self-approval denial and cross-customer report/complaint linkage.
- CI route coverage checks that API routes are not accidentally introduced without explicit permission or authentication.

This review did not constitute a complete line-by-line audit of every dynamic query, every output-rendering path, every attachment endpoint or every business-object relationship. Independent static analysis and penetration testing remain release gates.

## 5. Operational security review

- Production configuration validates minimum JWT/database secret length and rejects known placeholders.
- Compose binds database/API/web ports to loopback by default.
- A host preflight script checks .env permissions/Git exclusion, production mode, secret placeholders, loopback binds, Docker/Compose, wildcard listeners and a live HTTPS URL.
- A manual TLS/firewall/identity checklist was added.
- Off-site Restic backup script verifies the local coordinated database+attachment backup before upload and does not initialize/prune the remote repository automatically.
- Backup and restore scripts preserve manifest hashes; CI exercises a real isolated database+attachment restore probe.

Residual requirements:
- Configure and verify actual TLS certificate, reverse proxy, firewall/security group, trusted proxy IPs and host hardening.
- Provision the real off-site repository and secret-managed encryption password; test provider authentication and recovery escrow.
- Complete a witnessed restore drill in the deployment environment.
- Monitor authentication rate-limit responses, failed logins, audit events, service health and backup failures.
- Restrict Docker socket access; root access to the Docker daemon is effectively host root.

## 6. Verification evidence

Record the exact release commit SHA and CI run:
- Backend: completed success — run/job evidence ____________________
- Frontend: completed success — run/job evidence ____________________
- Containers: completed success — run/job evidence ____________________
- pip-audit report artifact/log reference: ____________________
- npm audit report artifact/log reference: ____________________
- External security test / penetration test: pending / reference ____________________

## 7. Approval

| Role | Name / signature | Date | Decision / conditions |
|---|---|---|---|
| Application owner | ____________________ | __________ | ____________________ |
| Information security owner | ____________________ | __________ | ____________________ |
| Laboratory technical manager | ____________________ | __________ | ____________________ |
| Laboratory quality manager | ____________________ | __________ | ____________________ |

Do not represent this repository/CI review as a completed independent penetration test or as proof of conformity/accreditation.
