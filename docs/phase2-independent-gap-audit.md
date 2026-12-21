# Phase 2 independent gap audit

**Repository:** llwwzzhh/lims17025-mvp  
**Target branch:** feature/enterprise-lims-iso17025  
**Baseline reviewed:** 0cae5fd7ac9a7c3dd3d79d5add1e7c450244c638  
**Audit status:** desk review of repository contents and CI evidence; not an on-site ISO/IEC 17025 assessment.

## Audit rules

A module is marked implemented only where repository artifacts and/or automated tests support that conclusion. A document or passing CI job is not proof of real laboratory effectiveness. This audit does not assert conformity, accreditation, or validation approval. No real customer data, equipment certificates, personnel authorizations, signatures, or historical evidence are fabricated.

## Priority-ranked findings

| Priority | Area / ISO/IEC 17025 theme | Existing evidence reviewed | Finding and required action |
|---|---|---|---|
| P0 | Intended use, impartiality, confidentiality, authorization (4.1–4.2, 5) | Identity/security APIs, role-based authorization tests, confidentiality and audit modules, system validation protocol | Software role and access controls exist. Still requires laboratory-approved role matrix, impartiality/conflict declarations, confidentiality undertakings, periodic access review and witnessed API/UI negative tests in the deployed environment. |
| P0 | Method selection, verification/validation, measurement traceability and uncertainty (7.2, 6.5, 7.6) | Method validation and change-impact APIs, uncertainty module, calibration/equipment APIs, optocoupler calculation and import workflows | Workflow scaffolding and calculation tests exist. Actual methods, intended-use ranges, decision rules, uncertainty models, traceability chain and representative optocoupler datasets must be approved and demonstrated by competent laboratory personnel. Software cannot supply these facts. |
| P0 | Result validity, review and reporting (7.7, 7.8) | Optocoupler tests/reliability/FA, report lifecycle and revision tests, PDF/report delivery paths | Core workflows exist. On-site acceptance still needs actual device families, approved limits, report layouts, signed review evidence, printer/PDF rendering checks and a documented monitoring plan. |
| P0 | Sample handling, technical records and data integrity (7.4, 7.5) | Sample/custody/aliquot workflows, append-only model tests, import provenance, audit events | Workflow and integrity controls are present. Validate actual barcode/label conventions, custody points, sample retention/storage conditions, raw-file retention and correction/retest practice using laboratory procedures. |
| P1 | Equipment, calibration, maintenance and intermediate checks (6.4, 6.5) | Equipment API, calibration impact restrictions, calibration-related tests | Substantial software support exists. Confirm each real instrument's inventory, calibration provider/certificate, due dates, range, uncertainty, intermediate checks, maintenance and out-of-service disposition. No equipment register can be considered complete without real records. |
| P1 | Personnel competence and authorization (6.2) | Personnel API and authorization-related workflows | Software support exists. Competence criteria, training, observed practical assessments, authorization scope and periodic reassessment remain evidence-based human approvals. |
| P1 | Document control and records (8.3, 8.4) | Controlled document APIs, read assignments, templates and append-only tests | Verify the complete controlled-document lifecycle in the target environment: review, approval, effective date, distribution, read acknowledgement, obsolete-copy prevention, retention and backup/retrieval. |
| P1 | Nonconforming work, complaints, corrective action and risk (7.10, 7.9, 8.5, 8.7) | NC/hold/retest, complaints, CAPA, risk, audit and management-review APIs | Workflows and regression tests exist. Validate escalation, impact assessment, customer notification, root-cause effectiveness checks and closure independence against real procedures. |
| P1 | Internal audit and management review (8.8, 8.9) | Audit finding links, management review actions and oversight documentation | Software support exists. Actual audit programme, auditor competence/independence, management inputs/outputs, minutes and tracked action effectiveness require controlled records. |
| P1 | External providers and proficiency testing / ILC (6.6, 7.7) | External provider and proficiency-testing modules and runbook | Workflow support exists. Provider approval, scope suitability, performance monitoring, PT/ILC selection, result interpretation and corrective actions require real provider/round data. |
| P1 | Production security and disaster recovery | Production operations and backup/restore runbooks, systemd timer, CI coordinated restore probe | CI validates syntax and an isolated test restore. Still requires TLS deployment, firewall review, secrets custody, encrypted off-site replication, retention, monitoring and a witnessed restore at the real site. |
| P1 | Dependency and application security assurance | Backend dependency audit, frontend npm audit, committed frontend/package-lock.json, npm ci in CI and frontend container build, authentication/upload/object-authorization regression tests | Dependency resolution is now lockfile-controlled for the frontend and CI checks advisories on the resolved tree. Final post-change CI must pass npm ci, npm audit, frontend tests/build and container build. Independent security testing, full-surface review and any organization-required SBOM/sign-off remain external assurance items. |
| P2 | Mobile/browser/printer/PDF acceptance | Responsive CSS regression test and report/PDF automation | Automated responsive checks exist but do not represent physical Android devices, supported browsers, printer drivers, paper sizes, PDF viewers or actual signed report output. Add a field acceptance protocol and retain actual evidence. |
| P2 | Training, release approval and controlled operating instructions | Existing runbooks and technical documentation | Create role-based training, a controlled release/quality approval package and end-user operating manual. Training attendance and approval signatures must be completed by the organization, not prefilled. |

## Existing software capabilities: do not duplicate

Repository review found existing implementations and tests for:
- identity, role authorization, confidentiality and audit trails;
- equipment and calibration lifecycle/impact controls;
- personnel, method validation and method-change impact;
- optocoupler sample/testing/import/report workflows, reliability and FA;
- uncertainty calculations and controlled report review/revision/delivery;
- sample custody and lifecycle, nonconforming work, complaints, CAPA and risk;
- controlled documents/read assignments, external providers and proficiency testing;
- management review, audit findings and system validation;
- database plus attachment backup and CI isolated restore verification;
- responsive mobile layout regression coverage.

The presence of an API/module is not equivalent to complete clause conformity or operational effectiveness. Review its actual workflow and tests before proposing a replacement.

## Immediate software/document actions

1. Publish a controlled field acceptance protocol for Android, browser, printer and PDF output with blank evidence and sign-off fields.
2. Add a production security preflight script/checklist that fails closed on unsafe host exposure and placeholder secrets, while never printing secret values.
3. Add a documented encrypted off-site backup template with explicit key-management and restore responsibilities; do not embed credentials or encryption keys.
4. Add a representative optocoupler calculation/method validation template with blank raw-data and independent-review sections; no synthetic result may be represented as real evidence.
5. Add role-based training, quality release approval and end-user handbook materials.
6. Maintain dependency/security review and regression gates; frontend lockfile provenance is now committed and the final npm ci pipeline must pass on the release commit.

## Limits and sign-off

This audit is a repository-based gap assessment, not an ISO/IEC 17025 clause-by-clause conformity assessment by an authorized assessor. The laboratory quality manager and technical manager must review the applicability of each requirement, approve local procedures, determine residual risks and sign the controlled assessment. Leave signatures and dates blank until actual review occurs.

| Role | Name / signature | Date | Decision / comments |
|---|---|---|---|
| Laboratory technical manager | ____________________ | __________ | ____________________ |
| Quality manager | ____________________ | __________ | ____________________ |
| Laboratory management representative | ____________________ | __________ | ____________________ |
