# System validation execution record template

> Controlled template only. Copy this record for each test case. Do not record a test as passed until it has been executed and objective evidence has been reviewed.

## A. Execution identity

| Field | Entry |
|---|---|
| Validation protocol ID / revision | |
| Test case ID / title | |
| Application release / version | |
| Git commit SHA | |
| Deployment environment | |
| Database migration head | |
| Browser / device / OS | |
| Test data set ID and checksum | |
| Tester / role | |
| Independent reviewer / role | |
| Execution start / end (with timezone) | |
| Linked change request / risk assessment | |

## B. Preconditions

- [ ] Validation environment is isolated from production.
- [ ] Synthetic or specifically authorized test data is used.
- [ ] Required users and role assignments are recorded.
- [ ] Required master data, methods, specifications, equipment states and calibration records are prepared.
- [ ] Database migration status and application health are recorded.
- [ ] No unapproved configuration changes occurred during execution.

Precondition details and evidence references:

| # | Precondition | Actual state | Evidence reference | Pass / fail |
|---|---|---|---|---|
| 1 | | | | |

## C. Test execution

**Objective:**  
[State the intended control or workflow being verified.]

**Risk addressed:**  
[Identify patient/customer, sample identity, measurement validity, data integrity, confidentiality, reporting or compliance risk.]

**Initial state:**  
[Record relevant entity identifiers and state before execution.]

| Step | Action / API request | Test input | Expected result | Actual result | Evidence reference | Pass / fail |
|---:|---|---|---|---|---|---|
| 1 | | | | | | |
| 2 | | | | | | |
| 3 | | | | | | |

**Expected database state:**  
[Describe records, relationships and status expected after the test.]

**Observed database state:**  
[Record read-only query/export reference and actual result. Do not attach secrets or credentials.]

**Audit trail verification:**  
[Record event IDs, actor, timestamp, entity, event type, reason and before/after state where applicable.]

## D. Evidence register

| Evidence ID | Description | Original filename / reference | SHA-256 | Captured by | Captured at | Storage reference |
|---|---|---|---|---|---|---|
| | | | | | | |

Evidence must be retained in the approved controlled repository. Screenshots alone are insufficient where API responses, database state, source files, calculations or audit records are needed to demonstrate the control.

## E. Deviations and impact

| Deviation ID | Expected vs actual | Severity / risk | Affected records / releases | Containment | Corrective action | Retest reference |
|---|---|---|---|---|---|---|
| | | | | | | |

Assess whether the deviation could affect previously generated results, reports, customer decisions, sample status, equipment validity, confidentiality or data integrity. Link any required nonconformity, CAPA, customer notification and retrospective review.

## F. Result and independent review

**Execution result:** Not executed / Pass / Fail / Blocked / Inconclusive

**Rationale:**  
[Explain why the result is supported by the evidence. For Blocked or Inconclusive, identify missing preconditions or evidence.]

**Residual risk / limitations:**  
[Record unresolved items and required controls.]

**Retest required:** Yes / No  
**Retest case / execution ID:**  
**Related regression cases executed:**  

| Review check | Reviewer finding | Evidence reference |
|---|---|---|
| Steps and expected results are unambiguous | | |
| Actual results are objective and reproducible | | |
| Evidence is complete and attributable | | |
| Deviations have impact assessment and disposition | | |
| Required retests and regression tests passed | | |
| Tester and approver separation is maintained | | |

Tester signature / date:  
Independent reviewer signature / date:  
Validation lead disposition / date:  

## G. Closure rules

- A test is **Pass** only when every mandatory expected result is demonstrated.
- A test is **Fail** when an expected control is not met or an unauthorized state change occurs.
- A test is **Blocked** when a precondition prevents meaningful execution; it is not a pass.
- A test is **Inconclusive** when evidence is insufficient, contradictory or not attributable.
- Failed tests require documented deviation handling, impact assessment, correction and successful retest.
- Critical failures affecting authorization, sample identity, raw-data integrity, result correctness, report approval or confidentiality block intended-use approval until resolved and independently verified.
- Never overwrite a failed execution. Create a new linked retest record and preserve the original result and evidence.
