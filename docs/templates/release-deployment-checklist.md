# Controlled release and deployment checklist

Use this checklist for each release candidate of the independent semiconductor laboratory LIMS. It is an operational control record, not a deployment automation script. Complete it against the exact commit and environment being released.

## 1. Release identity

| Field | Record |
|---|---|
| Release ID / version | |
| Candidate commit SHA | |
| Source branch | |
| Build artifact and checksum | |
| Database migration revision | |
| Deployment environment | |
| Release owner | |
| Quality approver | |
| Planned date / timezone | |
| Change requests included | |
| Known limitations | |

## 2. Pre-release gates

- [ ] Approved change requests and impact assessments are linked.
- [ ] Source is from the approved feature/release branch; main has not been directly modified.
- [ ] Peer review is complete.
- [ ] CI build, lint, type checks and required automated tests passed on the exact commit.
- [ ] Risk-based regression cases are executed and evidence is retained.
- [ ] No unresolved critical defect or unauthorized deviation remains.
- [ ] Security and dependency scans are reviewed.
- [ ] No secrets, test credentials or unauthorized customer data are present in artifacts.
- [ ] Database migrations are tested against a representative prior schema.
- [ ] Backup and restore readiness is confirmed.
- [ ] External integrations, scheduled jobs, storage and notification configuration are reviewed.
- [ ] User roles and least-privilege permissions are checked.
- [ ] User guidance and release notes are prepared.

## 3. Laboratory workflow smoke tests

| Workflow | Minimum check | Result / evidence |
|---|---|---|
| Customer and contract | Correct customer/contract association and isolation | |
| Sample receipt | Unique identity, acceptance inspection and traceability | |
| Custody and aliquots | Transfer acceptance and quantity conservation | |
| Test tasks | Authorized assignment and controlled method revision | |
| Equipment | Valid status and calibration evidence at measurement time | |
| Import | XLS/XLSX/CSV parsing, row validation and original file traceability | |
| Measurements | Units, calculation, correction history and operator attribution | |
| Reliability / FA / package | Evidence completeness and workflow permissions | |
| Nonconformity / CAPA | Failed result linkage, hold and independent release controls | |
| Report | Review, approval, versioning, PDF artifact and delivery evidence | |
| Audit trail | Critical state changes attributable and retained | |
| Confidentiality | Cross-customer and unauthorized access denied | |

## 4. Deployment execution

| Step | Action | Operator | Timestamp | Result / evidence |
|---:|---|---|---|---|
| 1 | Confirm deployment approval and freeze candidate identity | | | |
| 2 | Confirm target environment and access restrictions | | | |
| 3 | Verify backup completion and recoverability evidence | | | |
| 4 | Record current application and database versions | | | |
| 5 | Deploy the approved immutable artifact | | | |
| 6 | Apply approved migration plan | | | |
| 7 | Verify health checks and background job status | | | |
| 8 | Execute smoke tests using controlled synthetic records | | | |
| 9 | Verify logs, audit events, storage and notifications | | | |
| 10 | Obtain release authority confirmation before enabling intended users | | | |

## 5. Rollback / forward recovery

**Rollback trigger and decision authority:**  
**Last safe point for rollback:**  
**Database compatibility constraints:**  
**Backup identifier and checksum:**  
**Restore or forward-fix procedure reference:**  
**Expected recovery time / data loss objective:**  
**Person authorized to execute recovery:**  

If new writes have occurred under a changed schema, do not blindly restore or reverse migrations. Preserve post-deployment evidence, assess data integrity and follow the approved recovery plan.

## 6. Post-release monitoring

For the approved monitoring window, review:
- application errors and failed background jobs;
- import failures and duplicate/retry behavior;
- authorization denials and suspicious access;
- report generation and delivery errors;
- database integrity, storage availability and backup completion;
- calculation discrepancies and user-reported defects;
- sample/task/report state transitions and audit-event completeness.

| Monitoring item | Threshold / trigger | Actual observation | Action / owner |
|---|---|---|---|
| | | | |

## 7. Final disposition

**Release status:** Approved / Approved with restrictions / Rejected / Rolled back  
**Restrictions / known issues:**  
**Incident or deviation references:**  
**Application version and commit confirmed:**  
**Release owner / date:**  
**Independent quality approval / date:**  

A release is not considered validated for intended use solely because deployment succeeded or health checks are green. Intended-use approval requires completed validation evidence and formal authorization.
