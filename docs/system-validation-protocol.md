# LIMS intended-use validation protocol

## 1. Purpose and status

This protocol defines repeatable, evidence-based validation scenarios for the independent semiconductor testing laboratory workflow. It is a controlled test plan, not evidence that the application has already passed validation, is fit for production, or is accredited. Execute it against an isolated validation environment using synthetic data unless an approved validation plan explicitly permits otherwise.

Record the application version, commit SHA, environment, database migration head, browser/device, tester, execution timestamp, test data set, actual result, evidence reference, deviation/nonconformity reference, and independent reviewer for every run. Never mark an unexecuted scenario as passed.

## 2. Roles and separation of duties

Use distinct test accounts for:
- system administrator;
- sample registrar and sample inspector;
- test operator;
- technical reviewer;
- quality manager;
- report author, report reviewer, and report approver;
- customer-disposition requester, approver, and completion operator.

Verify both positive and negative authorization cases. A hidden UI control is not an authorization control: attempt the corresponding API request directly with an unauthorized account and expect a denial without state mutation.

## 3. Core end-to-end scenarios

| ID | Scenario | Expected result and evidence |
|---|---|---|
| VAL-SMP-001 | Register a customer-submitted optocoupler sample against an accepted contract | Unique sample identity; contract and customer traceability; audit event recorded. |
| VAL-SMP-002 | Submit a sample with broken seal, quantity mismatch, or identity discrepancy | Unconditional acceptance is blocked; quarantine/rejection and discrepancy evidence are retained. |
| VAL-SMP-003 | Attempt to start testing before independent receipt acceptance | Request is rejected; no task execution or result record is created. |
| VAL-SMP-004 | Transfer custody and reject a handover | Sample location remains unchanged until designated recipient accepts; rejection reason and events remain visible. |
| VAL-SMP-005 | Prepare aliquots concurrently against one parent sample | Allocated quantity never exceeds received quantity; independent approval is required before use. |
| VAL-RET-001 | Create and revise a retention plan | Draft revision does not replace active plan; approval by another user activates the new revision and preserves prior history. |
| VAL-RET-002 | Attempt return/destruction with open test tasks or unresolved aliquots | Disposition is blocked; no lifecycle state changes. |
| VAL-MET-001 | Record results against an approved controlled method and valid calibrated equipment | Result stores method version, equipment, operator, sample/unit and timestamp references. |
| VAL-MET-002 | Attempt result entry with expired/out-of-service equipment or unauthorized personnel | Server rejects the operation; no result is persisted. |
| VAL-IMP-001 | Import valid XLS, XLSX and CSV files | Parsed rows, validation outcome, source filename, original-file reference/hash and batch linkage are retained. |
| VAL-IMP-002 | Import malformed, duplicate, wrong-unit, out-of-range-format, and partially invalid rows | Invalid rows are identified; no silent coercion or unreviewed acceptance occurs; source file remains traceable. |
| VAL-IMP-003 | Re-submit the same source file | Duplicate handling is explicit and auditable; no unintended duplicate measurements are created. |
| VAL-REL-001 | Record reliability observations and complete a study | Approved method, equipment, stress conditions, authorized operator and observation history are traceable. |
| VAL-FA-001 | Close an FA case without structured source evidence | Closure is rejected; after valid evidence and independent review, closure timeline is retained. |
| VAL-NC-001 | Generate a nonconformity from a failed result | Original observation remains immutable; linked NC and applicable lot/sample hold are created atomically. |
| VAL-NC-002 | Attempt to release a hold while the linked NC remains open | Release is rejected; a passing retest alone does not clear the hold. |
| VAL-RPT-001 | Create, review and approve a formal report | Snapshot is versioned; author, reviewer and approver are different users; approved version is immutable. |
| VAL-RPT-002 | Revise an approved report | New version references the prior version and reason; prior approved snapshot and exported artifact remain retrievable. |
| VAL-RPT-003 | Export or deliver a report before final approval | Operation is rejected; no delivery record or formal PDF artifact is created. |
| VAL-RPT-004 | Deliver an approved report through each configured channel | Recipient, channel, evidence reference, operator, time and replacement/correction relationship are auditable. |
| VAL-SEC-001 | Attempt cross-customer access and access to confidential records without permission | Access is denied at the API layer; denied access does not disclose protected content. |
| VAL-AUD-001 | Review critical lifecycle transitions and append-only records | Actor, timestamp, before/after or event details, source record and reason are present and consistent. |
| VAL-BCP-001 | Restore database and attachment backup into an isolated environment | Record counts, key relationships, attachment hashes and application readiness are checked and signed off. |

## 4. Data integrity and concurrency tests

Run the following with controlled concurrent requests:
1. Two operators allocate aliquots from the same parent sample at the same time. The committed total must not exceed the received quantity.
2. Two users attempt to confirm or reject the same custody transfer. Exactly one terminal decision may succeed.
3. Two users attempt to create parallel report revisions from one approved version. Stale/parallel revision creation must fail closed.
4. A failed measurement and lot hold are committed in one transaction. Inject a failure between writes and verify neither partial state survives.
5. Two reviewers attempt to approve the same pending workflow item. Only one final transition may be recorded.
6. Retry an import after a simulated timeout. Idempotency/deduplication behavior must be deterministic and auditable.

Capture request identifiers, database state before/after, API responses, and relevant audit events. Verify that rejected concurrent operations leave no partial records.

## 5. Report and measurement correctness

Use a laboratory-approved synthetic data set with known expected values. Independently calculate representative CTR and other configured parameter results, unit conversions, rounding, acceptance decisions, and report summaries. Confirm that:
- customer specifications and approved methods, not software defaults, supply acceptance limits;
- raw observations are never silently overwritten by corrections or retests;
- the report identifies the applicable specification/method revisions and measurement conditions;
- any conformity statement uses the agreed decision rule and records the rule used;
- missing uncertainty, scope, calibration, or method evidence is surfaced as a warning/block according to the approved laboratory procedure, never represented as accreditation.

## 6. Defect handling and acceptance

For every failed scenario:
1. preserve the failed test evidence;
2. open a deviation/nonconformity and assess impact on prior records;
3. correct the defect on a non-main development branch;
4. add a regression test;
5. rerun the failed scenario and relevant neighboring scenarios;
6. obtain independent review before closure.

A validation scenario passes only when its expected result is demonstrated with retained evidence. The validation lead must review all deviations, unresolved risks, and impact assessments before approving intended use. Any material change to workflows, permissions, calculations, schema, import parsing, report generation, or infrastructure requires documented impact assessment and proportionate revalidation.

## 7. Validation sign-off record

Complete and approve a separate sign-off record containing:
- application release/version and commit SHA;
- environment and migration revision;
- approved intended use and exclusions;
- executed scenario IDs and evidence references;
- deviations and their disposition;
- unresolved limitations and risk acceptance;
- backup/restore result;
- validation lead and independent approver identities and dates;
- decision: approved for defined intended use, conditionally approved with controls, or not approved.

No production-use approval is implied by checking in this protocol.
