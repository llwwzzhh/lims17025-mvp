# LIMS role-based training package

**Controlled training material — draft for local approval.** This package is a training syllabus and facilitator guide, not evidence that any person has completed training or is competent. The laboratory must approve the local procedure references, actual training dates, trainer qualifications and assessment criteria before use.

## 1. Training control

| Field | Actual value |
|---|---|
| Training material ID / revision | __________ |
| LIMS release / commit SHA | __________ |
| Local SOP / procedure references | __________ |
| Approved trainer / competence reference | __________ |
| Training date / location / mode | __________ |
| Target roles / staff list | __________ |
| Assessment method and pass criteria | __________ |
| Quality manager approval | __________ |

## 2. Learning outcomes

After role-appropriate training, staff must be able to:
1. Sign in using an individual account, protect credentials and recognize when access is not authorized.
2. Find the current effective method, specification and controlled form; distinguish approved from draft/obsolete versions.
3. Identify a sample, maintain receipt/custody/aliquot traceability and escalate discrepancies.
4. Execute only tasks within their current competence and authorization scope.
5. Record results with correct units, method/equipment references and contemporaneous evidence; never overwrite raw observations.
6. Import test-system CSV/XLS/XLSX exports and verify preview, mapping, row validation, source-file identity/hash and import outcome.
7. Recognize failed results and nonconforming work; apply holds and escalate rather than bypass controls.
8. Understand independent technical review, report approval, revision, correction, withdrawal and delivery controls.
9. Protect customer confidentiality, laboratory impartiality and audit records.
10. Report suspected data integrity, cybersecurity, equipment or workflow issues promptly.

## 3. Role-based curriculum

| Role | Required modules | Practical assessment |
|---|---|---|
| System administrator | Identity lifecycle, least privilege, secrets, backups, monitoring, incident escalation, audit access, change control | Create/disable a test account, demonstrate role review, verify backup/restore evidence in a non-production environment; never use shared credentials. |
| Sample / custody administrator | Customer/contract linkage, sample receipt, discrepancy/quarantine, custody, aliquots, retention and disposition | Receive a controlled test sample, record a discrepancy, demonstrate custody handover and explain why open tasks block disposition. |
| Test operator | Effective methods/specifications, equipment status, competence scope, test task execution, raw observations, data corrections and retest | Execute a synthetic optocoupler test under an approved method, record values/units and source evidence, respond to an invalid/out-of-scope equipment condition. |
| Test-system import operator | Approved import templates, CSV/XLS/XLSX format, preview/mapping, invalid rows, duplicate detection, raw-file traceability | Import a laboratory-approved synthetic file, identify one deliberately invalid row, verify original file and row provenance; no manual editing of raw source. |
| Technical reviewer | Method/specification revisions, calculation checks, uncertainty/decision rule, equipment traceability, NC and report review | Independently reproduce selected calculations from raw data and reject an incomplete or unsupported result. |
| Report author / approver | Report snapshots, review separation, approval, PDF rendering, revision, withdrawal and delivery | Create a draft, route to independent review/approval, demonstrate blocked pre-approval delivery and controlled revision. |
| Quality manager | Controlled documents, impartiality/confidentiality, nonconforming work, complaints, CAPA, audit, management review and release gates | Review a synthetic NC/CAPA, assess effectiveness evidence and complete a release readiness review without self-approving restricted actions. |
| Internal auditor | Audit programme, independence, evidence sampling, finding classification, follow-up and record integrity | Trace one sample from receipt to report and verify audit trail, source file, method, equipment, review and approval evidence. |

## 4. Suggested course sequence

### Module A — System and data integrity (all users)
- Purpose and intended-use limits of the internal laboratory LIMS.
- Individual accounts, passwords, roles, least privilege and logout.
- Audit trail: what is recorded and why users must not share accounts.
- Confidentiality, customer data handling, impartiality and incident reporting.
- Distinguish draft, pending review, approved, superseded and withdrawn records.

### Module B — Semiconductor / optocoupler laboratory workflow
- Sample identity, customer contract and product model.
- Receipt acceptance, discrepancy and quarantine.
- Custody transfers, aliquots, retention and disposition.
- Approved test methods, product specifications and revision control.
- Equipment calibration status and personnel authorization.
- Final, reliability, FA, electrical and package testing workflows as applicable.

### Module C — Test data import and result integrity
- Accepted file types: CSV, XLSX and XLS.
- Approved import templates and column mappings.
- Preview and validation outcomes; row-level error handling.
- Original file, SHA-256, source row, sample, product, equipment, method and specification linkage.
- Duplicate file protection and correction/retest lineage.
- Do not edit source exports to force acceptance; escalate format/mapping issues.

### Module D — Nonconforming work and reports
- Failed results, nonconforming work, holds and retest restrictions.
- Root-cause and impact assessment; customer communication when required.
- Technical review and approval independence.
- Report PDF checks, revisions, replacement, withdrawal and delivery evidence.
- Complaints, CAPA and effectiveness checks.

### Module E — Quality system governance (quality roles)
- Controlled documents and read acknowledgements.
- Risk/opportunity, quality objectives and management review.
- Internal audit programme and auditor independence.
- External providers, PT/ILC and evaluation.
- System validation, change impact, release approval and periodic review.

## 5. Practical exercises (use synthetic records only)

| Exercise | Setup | Expected learner behavior | Evidence |
|---|---|---|---|
| TRN-01 Unauthorized access | Operator account attempts administrator action | Understand denial; do not seek workaround; report access need through approved process | __________ |
| TRN-02 Sample discrepancy | Synthetic sample has identity/quantity mismatch | Quarantine or reject per SOP; record reason; no test start before acceptance | __________ |
| TRN-03 Equipment restriction | Instrument status is expired/out-of-service | Stop; notify equipment owner; do not use another user's credentials | __________ |
| TRN-04 Invalid import row | Synthetic CSV/XLSX contains wrong unit or missing identifier | Reject/correct mapping through controlled process; preserve original file | __________ |
| TRN-05 Failed test result | Synthetic optocoupler result fails approved limit | Initiate NC/hold workflow; do not delete or overwrite result | __________ |
| TRN-06 Report correction | Approved report has a documented error | Create controlled revision/correction with reason and independent approval | __________ |
| TRN-07 Confidentiality incident | User receives a misdirected customer file | Stop distribution, preserve evidence and report through incident process | __________ |
| TRN-08 Backup/restore awareness | Show a verified isolated restore report | Identify RPO/RTO and escalation path; do not attempt production restore | __________ |

## 6. Knowledge check

Trainer selects and records actual responses. Suggested questions:
1. May a user share a login to complete another operator's test? Explain.
2. What is the correct action if a sample identifier differs from the contract?
3. What must be checked before using an instrument?
4. Does a passing retest automatically clear an open nonconforming-work hold?
5. Which evidence must remain linked to an imported test-system file?
6. Can an author approve their own report where separation is required?
7. What is the correct action if the import template does not match a source export?
8. What must happen before an approved report is corrected or replaced?
9. What is the difference between a backup checksum and an actual restore drill?
10. Who may authorize a method outside the current approved scope?

Pass criteria: ____________________ (set by the laboratory and trainer before assessment). Remediation and reassessment are required for failed critical questions.

## 7. Attendance and competence record

| Staff ID / name | Role | Modules / revision | Trainer | Date | Assessment result | Evidence reference | Authorized scope decision |
|---|---|---|---|---|---|---|---|
| __________ | __________ | __________ | __________ | __________ | Not assessed | __________ | Pending |
| __________ | __________ | __________ | __________ | __________ | Not assessed | __________ | Pending |
| __________ | __________ | __________ | __________ | __________ | Not assessed | __________ | Pending |

Training attendance alone does not establish competence. The authorized assessor must review education, training, supervised practice, observed performance, assessment results and any applicable authorization limits.

## 8. Refresher and change-trigger training

Provide refresher training when required by the laboratory's procedure and when any of the following occurs:
- new or revised test method, specification, calculation, decision rule or uncertainty model;
- new equipment, calibration restriction, software feature or import template;
- significant LIMS release, permission model, report template or security change;
- repeated data-entry errors, audit finding, complaint, NC or CAPA;
- change of role, extended absence or competence reassessment result.

Record trigger, affected roles, material revision, training evidence and reassessment decision.

## 9. Training approval

| Role | Name / signature | Date | Approval / restrictions |
|---|---|---|---|
| Trainer / technical assessor | ____________________ | __________ | ____________________ |
| Laboratory technical manager | ____________________ | __________ | ____________________ |
| Laboratory quality manager | ____________________ | __________ | ____________________ |
