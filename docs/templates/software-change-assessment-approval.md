# Controlled software change assessment and approval

This procedure governs changes to the independent semiconductor laboratory LIMS, including source code, database schema, configuration, import parsers, calculations, reports, permissions, infrastructure and integrations. It is a control template; approval and deployment must be recorded in the actual controlled workflow.

## 1. Change request

| Field | Record |
|---|---|
| Change ID | |
| Requester / date | |
| Business owner | |
| Change category | Defect / enhancement / security / configuration / migration / infrastructure |
| Affected modules and users | |
| Business justification | |
| Intended behavior | |
| Current behavior / limitation | |
| Acceptance criteria | |
| Planned release | |
| Source branch | |
| Target branch | Must not be main directly |
| Related incident / deviation / CAPA | |

## 2. Impact assessment

Assess every applicable item and cite evidence. Mark N/A with a rationale.

| Impact domain | Assessment |
|---|---|
| Sample identity, receipt, custody, aliquots and retention | |
| Test task lifecycle and authorization | |
| Method and specification control / effective dates | |
| Equipment, calibration and environmental conditions | |
| XLS / XLSX / CSV import, validation, deduplication and original-file traceability | |
| Electrical and optocoupler calculations, units, rounding and decision rules | |
| Reliability, package inspection and failure analysis | |
| Raw data immutability, correction and retest lineage | |
| Nonconformity, CAPA and sample/lot holds | |
| Report content, approval, revision, artifact and delivery | |
| Customer confidentiality, impartiality and access control | |
| Audit events, retention and evidence preservation | |
| API compatibility and external integrations | |
| Database schema, migration, indexes, constraints and data backfill | |
| Scheduled jobs, notifications and idempotency | |
| Backup, restore, availability and performance | |
| Mobile/browser compatibility and accessibility | |

**Risk classification:** Critical / High / Medium / Low  
**Rationale and foreseeable failure modes:**  
**Affected historical records / report population:**  
**Retrospective review required:** Yes / No, with rationale  
**Revalidation required:** Yes / No, with rationale

## 3. Implementation and review controls

- [ ] Work is performed on a feature/fix branch; main is not modified directly.
- [ ] Acceptance criteria are testable and traceable to requirements.
- [ ] Security, privacy and least-privilege implications are reviewed.
- [ ] Database migrations are forward-tested and have a documented recovery strategy.
- [ ] Existing records remain traceable; no destructive rewrite of original measurement evidence.
- [ ] Calculation changes include independently calculated reference cases and boundary tests.
- [ ] Import changes include valid, invalid, duplicate and adversarial file cases.
- [ ] Report changes include approval, version lineage and artifact regression checks.
- [ ] Peer review is completed by someone other than the implementer where required.
- [ ] No secrets, real customer data or confidential laboratory records are committed to source control.

Code review reference:  
Security review reference:  
Migration review reference:  
Test report reference:

## 4. Verification plan

| Test ID | Requirement / risk | Test level | Expected outcome | Evidence reference | Result |
|---|---|---|---|---|---|
| | | Unit / API / integration / end-to-end / migration / security | | | |

Required coverage must be selected from the risk-based regression matrix. Record skipped tests and obtain documented risk approval; critical tests cannot be waived to permit release.

## 5. Release and rollback

**Release candidate commit SHA:**  
**Build artifact identifier and checksum:**  
**Deployment environment:**  
**Migration revision:**  
**Deployment owner:**  
**Planned deployment window:**  
**Pre-deployment backup reference:**  
**Rollback trigger:**  
**Rollback procedure and owner:**  
**Data compatibility / forward-fix constraints:**  
**Post-deployment smoke tests:**  

Do not assume a database rollback is safe after new writes. Where schema or data transformations are not reversible, document a forward-recovery procedure and tested backup restore plan.

## 6. Approval and closure

| Gate | Name / role | Decision | Notes / evidence | Date |
|---|---|---|---|---|
| Request/business owner | | | | |
| Technical lead | | | | |
| Quality impact reviewer | | | | |
| Security/privacy reviewer, if applicable | | | | |
| Validation lead, if applicable | | | | |
| Release authority | | | | |

**Final status:** Draft / In assessment / Rejected / Approved for implementation / In verification / Approved for release / Released / Rolled back / Closed

Implementation approval is not release approval. Release approval requires objective test evidence, completed impact assessment, resolved critical defects and authorization by the designated release authority.
