# LIMS controlled release and quality approval package

**Status: approval template — not approved.** This package is designed for review by the laboratory quality manager, technical manager, infrastructure/security owner and release authority. Blank fields must be completed with actual evidence. A checked CI pipeline is not a substitute for intended-use validation, local deployment acceptance or management approval.

## 1. Release identification

| Field | Actual value |
|---|---|
| Release identifier | __________ |
| Exact feature branch commit SHA | __________ |
| Source branch | feature/enterprise-lims-iso17025 |
| Database migration head | __________ |
| Deployment environment | __________ |
| Planned deployment date/time/timezone | __________ |
| Change request / ticket | __________ |
| Release owner | __________ |
| Rollback / recovery owner | __________ |
| Applicable intended use and exclusions | __________ |

## 2. Release scope and change summary

Complete the list for the exact release candidate:
- Included modules / workflows: ______________________________
- Included database migrations: ______________________________
- Calculation, method, specification or decision-rule changes: ______________________________
- Import parser / file format / mapping changes: ______________________________
- Report template / PDF / delivery changes: ______________________________
- Permission / authentication / session / security changes: ______________________________
- Infrastructure / container / backup / TLS changes: ______________________________
- Documentation / training material revisions: ______________________________
- Explicitly excluded features or unsupported use: ______________________________

## 3. Mandatory release gates

| Gate | Required evidence | Reviewer | Status / evidence reference |
|---|---|---|---|
| Source integrity | Exact commit SHA, reviewed diff, feature branch only, no main modification | Release owner | __________ |
| CI | Backend, Frontend, Containers all completed success on the exact SHA | Engineering reviewer | __________ |
| Dependency security | pip-audit and npm audit results for the exact SHA; all critical/high findings fixed or formally risk-accepted with controls and due date | Security owner | __________ |
| Authentication / authorization | Role matrix, route authorization coverage, inactive-user test, direct API denial tests, cross-record isolation tests | Security / quality | __________ |
| Upload and import | Size/type/parser/ZIP limits, duplicate handling, original-file hash, row provenance and malicious-file regression tests | Technical reviewer | __________ |
| Data integrity | Append-only history, corrections/retests, audit events, concurrency and transaction tests | Technical reviewer | __________ |
| Method and calculation | Approved method revision, independently checked expected calculations, uncertainty/decision-rule evidence | Technical manager | __________ |
| Equipment and personnel | Actual equipment/calibration status and staff competence/authorization records | Technical manager | __________ |
| Report lifecycle | Independent author/reviewer/approver, approved PDF, revision/correction/withdrawal and delivery tests | Quality manager | __________ |
| System validation | Executed intended-use validation protocol, deviations assessed/closed, actual test environment and evidence | Validation lead | __________ |
| Field acceptance | Android/browser/PDF/printer protocol executed for supported device matrix | User acceptance owner | __________ |
| Deployment security | Host preflight, TLS certificate, reverse proxy, firewall/security group, secrets and admin access evidence | Infrastructure/security | __________ |
| Backup | Coordinated database+attachment backup verified and encrypted off-site snapshot recorded | Backup owner | __________ |
| Restore | Isolated full restore with migration, record, attachment hash and representative PDF/raw-file checks | Backup owner / reviewer | __________ |
| Training | Role-specific training and competence/authorization records for affected staff | Training owner | __________ |
| Documentation | Approved SOP references, end-user manual, operational runbooks and controlled distribution | Document controller | __________ |

## 4. Security and residual risk register

| Finding / risk | Severity | Affected assets / workflows | Mitigation / compensating control | Owner | Due date | Residual risk acceptance |
|---|---|---|---|---|---|---|
| __________ | __________ | __________ | __________ | __________ | __________ | __________ |
| __________ | __________ | __________ | __________ | __________ | __________ | __________ |

No critical/high issue may be silently waived. Any accepted residual risk requires documented rationale, owner, compensating control, expiry/review date and authorized approval.

## 5. Data protection and change impact

Assess and record:
- whether existing records or customer data are transformed by migrations;
- whether report snapshots, audit events, source files or attachment references are affected;
- whether method/specification changes require re-verification/revalidation;
- whether equipment calibration findings require retrospective result impact assessment;
- whether roles/permissions change user access;
- whether customer notification, report correction or withdrawal is required;
- whether retention, backup, privacy or confidentiality controls change.

Impact assessment and evidence: ______________________________

## 6. Deployment plan

1. Confirm change approval and maintenance window.
2. Verify target host, disk capacity, TLS endpoint, firewall and administrator access.
3. Record current release SHA, database migration head and service state.
4. Create coordinated database+attachment backup and verify its manifest.
5. Confirm encrypted off-site copy and repository snapshot.
6. Deploy only the approved immutable release commit.
7. Apply migrations using the controlled startup process; capture logs and resulting revision.
8. Run health/readiness checks and approved smoke tests.
9. Verify login, role restrictions, sample/test/import/report/audit path with authorized validation records.
10. Confirm backup scheduling, monitoring and alert delivery.
11. Record actual start/end time, operator, evidence and deviations.

Actual deployment record: ______________________________

## 7. Rollback and recovery plan

Do not assume an application image rollback is safe after a schema migration. Define the exact recovery action before deployment.

- Previous release SHA/image digest: __________
- Pre-release backup manifest and SHA-256: __________
- Off-site snapshot ID: __________
- Database migration compatibility assessment: __________
- Rollback decision authority: __________
- Recovery owner and contact path: __________
- Isolated restore validation evidence: __________
- Criteria to stop deployment / invoke recovery: __________

If migration changes data, prefer a reviewed forward fix or coordinated restore into a separately verified target. Never use a production database as an exploratory downgrade/restore target.

## 8. Deviations and release decision

| Deviation / NC ID | Impact | Containment | Disposition | Evidence / reviewer |
|---|---|---|---|---|
| __________ | __________ | __________ | __________ | __________ |

Release decision:
- ☐ Approved for the defined intended use and listed environment
- ☐ Conditionally approved with documented controls/restrictions
- ☐ Not approved; release blocked

Conditions, restrictions, review date and affected users: ______________________________

## 9. Required approvals

| Role | Name | Signature | Date | Decision / comments |
|---|---|---|---|---|
| Engineering / release owner | __________ | __________ | __________ | __________ |
| Infrastructure owner | __________ | __________ | __________ | __________ |
| Information security owner | __________ | __________ | __________ | __________ |
| Laboratory technical manager | __________ | __________ | __________ | __________ |
| Laboratory quality manager | __________ | __________ | __________ | __________ |
| Laboratory management / release authority | __________ | __________ | __________ | __________ |

The release is not approved until all required gates and signatures are complete. No approval, signature, training attendance, validation result or deployment evidence is implied by this blank template.
