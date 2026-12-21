# Phase 2 release notes — security and operational readiness

## Release status

- Branch: feature/enterprise-lims-iso17025
- Release status: candidate documentation and security hardening; not approved for production by this document.
- Reviewed software baseline: `ddb6592e9961943e92020f9c131d9c822affceba`.
- Lockfile-backed frontend build verification: CI run `50702594532` passed Backend, Frontend and Containers (job IDs: `156454688858`, `156454688661`, `156454688835`). The final documentation commit receives its own CI run; use that exact HEAD/run as the final branch evidence.
- Main branch: unchanged by this phase.

## Delivered in this phase

### Independent gap audit
- Added docs/phase2-independent-gap-audit.md.
- Recorded evidence-based distinction between implemented software workflows, remaining software/document work and real laboratory evidence/approval obligations.
- Identified highest-priority remaining operational proof: intended-use validation, actual method/calculation verification, actual equipment/personnel authorization, TLS/firewall and restore evidence, and on-device/print acceptance.

### Field acceptance
- Added docs/field-acceptance-android-browser-printer-pdf.md.
- Added blank test matrices for Android phones, supported desktop browsers, PDF viewers and physical printers.
- Included defect/retest and independent sign-off fields; no actual device result is prefilled.

### Optocoupler method and calculation evidence
- Added docs/templates/optocoupler-method-validation-record.md.
- Covers method verification/validation, actual operating conditions, traceability, raw-data lineage, CTR calculation confirmation, uncertainty budget, decision rule, deviations and approvals.
- All actual measurement values and signatures remain blank.

### Training and end-user operations
- Added docs/training-role-based-curriculum.md with role-based curricula, practical exercises, knowledge check, competence and refresher training records.
- Added docs/user-manual-zh-CN.md covering sample receipt, test tasks, CSV/XLS/XLSX import, optocoupler results, equipment/personnel, NC/CAPA, reports and controlled records.

### Production and disaster recovery readiness
- Added docs/production-security-checklist.md and scripts/preflight-production.sh.
- Added docs/encrypted-offsite-backup.md, ops/restic/backup.env.example and scripts/backup-lims-offsite-restic.sh.
- Off-site backup uses Restic encryption; repository password and provider credentials remain external to Git.
- Upload script verifies the local coordinated backup manifest and exact database/attachment payloads, refuses uninitialized repositories and does not prune retention automatically.
- Added CI syntax validation for the new shell scripts and Nginx configuration.

### Security hardening and audit

- Committed the CI-generated `frontend/package-lock.json` (87,348 bytes; SHA-256 `51662c5793a23fa46e0b0bc68da3536d7ee0a33df9da459177674fcdf5ef6d62`) after confirming its provenance against the Node 22 CI resolution.
- Switched the frontend CI install and production container build to `npm ci`; final CI evidence is recorded against the exact release commit.
- Added backend pip-audit and frontend npm audit checks to CI.
- Upgraded vulnerable Python dependencies including FastAPI, python-multipart, PyJWT, pytest and pytest-asyncio.
- Upgraded Vitest to remediate vulnerable worker/mocker dependencies.
- Corrected authorization coverage tests to traverse FastAPI's nested included-router tree and explicitly assert that the current-user endpoint requires authentication.
- Added rate limiting to the exact authentication token endpoint at the Nginx ingress (5 requests/minute with a burst of 5; returns HTTP 429 when exceeded).
- Added frontend regression tests for the ingress security contract and container CI validation with nginx -t.

## Important limitations

- This phase does not create or certify actual cloud storage, provider identity, encryption-password escrow, off-site snapshot retention or restore evidence. Those require an organization-approved provider and host configuration.
- The production preflight script requires the deployed HTTPS URL and checks a live TLS endpoint; it does not replace external TLS scanning, firewall/security-group review or independent penetration testing.
- Nginx authentication rate limiting uses the immediate remote peer address. If deployed behind an upstream reverse proxy, configure trusted proxy IP ranges and real-client-IP handling at the Nginx ingress before relying on per-client rate limiting. Never trust arbitrary forwarded headers.
- Android, browser, PDF and printer acceptance protocols remain blank until executed on actual supported devices and equipment.
- Method validation/calculation templates require real optocoupler data, approved specifications/methods, traceable equipment and independent review.
- Training material does not mean any staff member has been trained or authorized.
- Release approval package remains unsigned until actual validation, security, deployment, restore, training and management evidence is reviewed.

## CI evidence

- Lockfile reproducibility baseline `ddb6592e9961943e92020f9c131d9c822affceba`: run `50702594532`, Backend/Frontend/Containers all success; Frontend job `156454688661` executed `npm ci`, `npm audit --audit-level=high`, tests and build; Containers job `156454688835` built the frontend image with `npm ci`.
- At final approval, record the exact final feature-branch HEAD and its own corresponding GitHub Actions run. Do not reuse CI evidence from a different commit.
