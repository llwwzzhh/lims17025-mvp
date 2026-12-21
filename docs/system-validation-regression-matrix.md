# Risk-based regression test matrix

This matrix defines minimum regression coverage after changes to the independent semiconductor laboratory LIMS. It is a planning baseline, not evidence of execution or passing tests. The change owner must add affected cases based on code, schema, configuration, integration and data-impact analysis.

## 1. Risk levels and release gates

| Risk | Examples | Minimum release gate |
|---|---|---|
| Critical | Authentication/authorization bypass, sample identity mix-up, raw-data mutation/loss, incorrect calculation or conformity decision, report approval bypass, cross-customer disclosure | Block release until fixed; targeted tests, full affected workflow regression and independent review pass. |
| High | Import parsing, method/specification versioning, calibration validity, retest, nonconformity/hold, report revision/delivery, backup/restore | All directly affected cases and linked end-to-end workflows pass; deviations formally assessed. |
| Medium | Search/filter, dashboards, noncritical notifications, configurable labels and exports not used for decisions | Targeted tests plus smoke tests; verify no impact on protected data or workflow state. |
| Low | Cosmetic layout and help text | Visual smoke test and accessibility/basic navigation check; no workflow or data change. |

## 2. Regression coverage

| Change area | Mandatory regression cases | Additional checks |
|---|---|---|
| Identity, roles, permissions | VAL-SEC-001; direct API denial tests for every changed permission | Role defaults, inactive users, token expiry, cross-customer and object-level authorization. |
| Sample receipt and identity | VAL-SMP-001 to 003 | Duplicate codes, contract mismatch, seal/quantity discrepancy, concurrent registration, lifecycle history. |
| Custody and aliquots | VAL-SMP-004 to 005 | Accept/reject races, quantity conservation, parent-child traceability, unauthorized transfer. |
| Retention and disposition | VAL-RET-001 to 002 | Revision history, extension approval separation, open-task/hold checks, irreversible disposition evidence. |
| Methods and technical scope | VAL-MET-001 to 002; VAL-RPT-001 | Effective dates, version freeze, out-of-scope warning, change impact, no implied accreditation claim. |
| Equipment and calibration | VAL-MET-001 to 002 | Calibration effective at measurement time, failed/expired certificate, equipment restriction and impact assessment. |
| Import pipeline | VAL-IMP-001 to 003 | XLS/XLSX/CSV encodings, formula cells, blank/duplicate rows, locale decimals, units, oversized files, parser exceptions, idempotency and original-file hash. |
| Electrical / optocoupler calculations | VAL-RPT-001; calculation-specific golden-data tests | CTR and configured parameter formula, unit conversion, rounding, boundary values, missing inputs and decision-rule behavior. |
| Reliability workflow | VAL-REL-001 | Stress-condition completeness, observation correction history, retest linkage and report snapshot consistency. |
| Failure analysis | VAL-FA-001 | Evidence attachment integrity, event chronology, closure permissions and linked nonconformity. |
| Nonconformity and CAPA | VAL-NC-001 to 002 | Atomic hold creation, linked source observation, extension review, effectiveness verification and closure separation. |
| Report generation and delivery | VAL-RPT-001 to 004 | PDF content, revision lineage, immutable artifact, delivery evidence, recipient validation and correction notice. |
| External providers / outsourced results | Existing provider and external-result workflow tests | Provider approval validity, scope fit, result review, raw attachment hash, deadline and nonconformity linkage. |
| Audit trail / append-only evidence | VAL-AUD-001 | Update/delete attempts, event ordering, actor attribution, timestamps and transaction rollback. |
| Database migrations | All tests touching changed tables | Fresh database migration, upgrade from previous supported revision, constraints, indexes, rollback/recovery plan. |
| Backup and restore | VAL-BCP-001 | Attachment/object-store consistency, hashes, referential integrity, restore time and readiness checks. |
| User interface / API contract | All affected API tests and workflow smoke tests | Validation errors, pagination, filtering, localization, mobile viewport and server-side authorization. |

## 3. Change-impact selection record

Complete this section for every change request or pull request.

| Field | Record |
|---|---|
| Change request / PR | |
| Source branch and commit | |
| Changed files / modules | |
| Database tables / migrations | |
| API endpoints / permissions | |
| Calculations / decision rules affected | |
| Import/export formats affected | |
| Reports / templates affected | |
| Integrations / scheduled jobs affected | |
| Data migration or retrospective review needed | |
| Risk level and rationale | |
| Selected regression case IDs | |
| Excluded cases and rationale | |
| Tester and independent reviewer | |

## 4. Minimum automated checks

Where applicable, CI should run:
1. formatter, linter and static type checks;
2. unit tests for validators, calculations, parsers and state transitions;
3. API tests for authorized and unauthorized roles;
4. database integration tests against the supported database engine;
5. migration tests from the previous supported schema revision;
6. concurrency and idempotency tests for critical workflows;
7. report rendering and golden-file/content assertions;
8. dependency and secret scanning;
9. full affected end-to-end tests on an isolated environment.

A green CI run does not replace controlled validation, independent review, or documented approval for intended use.

## 5. Release decision

Release evidence must identify the exact commit SHA and environment. Record test run IDs, pass/fail/blocked status, logs and evidence locations. Any skipped test requires a written rationale and risk approval. No unresolved critical defect may be waived through this matrix. High-risk deviations require documented impact assessment and approval by the designated quality authority before release.

**Decision:** Approved / Conditionally approved / Rejected  
**Conditions and residual risks:**  
**Quality approval / date:**  
**Technical approval / date:**  
