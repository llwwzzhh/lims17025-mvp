# Validation deviation and retrospective impact assessment

Use this controlled record whenever a validation test fails, is blocked by an unexpected condition, or identifies a defect that may affect released or historical laboratory records. This template does not authorize a deviation or customer notification; follow the laboratory's approved quality procedures.

## 1. Identification

| Field | Record |
|---|---|
| Deviation ID | |
| Related validation case / execution ID | |
| Detection date and timezone | |
| Detected by / role | |
| Application version and commit SHA | |
| Environment | |
| Affected module / endpoint / job | |
| Related change request / incident / CAPA | |

## 2. Description and containment

**Expected behavior:**  
**Observed behavior:**  
**Reproduction steps:**  
**Frequency / conditions:**  
**Initial severity:** Critical / High / Medium / Low

Immediate containment actions, owner and timestamp:

| Action | Owner | Completed at | Evidence |
|---|---|---|---|
| | | | |

Do not delete, overwrite or repair original raw evidence while containing the issue. Preserve logs, source files, database snapshots and report artifacts under controlled access.

## 3. Scope of impact

Assess and record each applicable area; use "not applicable" only with a reason.

| Impact area | Assessment questions | Finding / evidence |
|---|---|---|
| Sample identity and custody | Could samples, aliquots, lots or customer ownership be confused? | |
| Raw data and imports | Could source files, parsed values, units, timestamps, hashes or row mappings be lost or altered? | |
| Calculations and decisions | Could formulas, conversions, rounding, uncertainty or conformity decisions be incorrect? | |
| Methods and specifications | Could an obsolete, unapproved or out-of-scope revision be used? | |
| Equipment and calibration | Could affected measurements have been made using restricted or invalid equipment? | |
| Reliability / FA | Could study conditions, observations, evidence or conclusions be incomplete? | |
| Nonconformity and CAPA | Could holds, linked investigations, approvals or effectiveness checks be bypassed? | |
| Reports and delivery | Could an unapproved, incorrect or superseded report have been issued? | |
| Confidentiality and impartiality | Could unauthorized users or customers have accessed protected information? | |
| Audit trail | Could actor, time, reason, source or historical state be missing or unreliable? | |
| External providers | Could outsourced results or provider scope/approval be affected? | |

## 4. Retrospective review population

Define the affected population using reproducible selection criteria. Do not rely only on manually sampled records when a complete query or export is feasible.

| Population dimension | Start/end dates | Query or selection rule | Count | Reviewed by | Evidence |
|---|---|---|---:|---|---|
| Samples / lots | | | | | |
| Test records / import batches | | | | | |
| Equipment / calibration periods | | | | | |
| Reports / delivered artifacts | | | | | |
| Customers / external providers | | | | | |

Record query text or report parameters, extraction timestamp, export checksum and exclusions. Reconcile selected records to source-system counts.

## 5. Risk decision and actions

**Potential consequence:**  
**Likelihood and severity rationale:**  
**Risk level:** Critical / High / Medium / Low  
**Customer impact:** None identified / Potential / Confirmed  
**Regulatory or accreditation impact:** None identified / Potential / Confirmed / Requires expert assessment

| Required action | Owner | Due date | Completion evidence |
|---|---|---|---|
| Correct software/configuration defect | | | |
| Reprocess or independently recalculate affected data | | | |
| Restrict, withdraw or correct affected reports | | | |
| Notify affected customer(s), where required | | | |
| Open nonconformity / CAPA | | | |
| Add automated regression coverage | | | |
| Revalidate affected intended use | | | |

## 6. Verification and closure

- [ ] Root cause and contributing factors are documented.
- [ ] Containment is effective and evidence is retained.
- [ ] Affected population is defined and reconciled.
- [ ] Retrospective review is complete or an approved plan remains open.
- [ ] Customer/report impact is assessed and required communication completed.
- [ ] Corrective action is implemented on a non-main development branch.
- [ ] Regression tests pass on the exact candidate commit.
- [ ] Independent reviewer verifies evidence and residual risk.
- [ ] Validation lead and quality authority approve closure.

**Residual risk and rationale:**  
**Closure decision:** Open / Contained / Corrected pending retest / Closed  
**Prepared by / date:**  
**Independent reviewer / date:**  
**Quality authority / date:**

A deviation must not be closed solely because code was changed or CI passed. Closure requires evidence that the original failure is corrected, affected records are addressed, and the risk of recurrence is controlled.
