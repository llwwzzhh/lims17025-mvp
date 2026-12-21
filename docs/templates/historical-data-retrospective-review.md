# Historical laboratory data and report retrospective review

This controlled template is used when a software defect, method/specification change, equipment/calibration issue, import defect, calculation correction or other event may affect previously recorded laboratory data or issued reports. It does not replace the laboratory's approved nonconformity, customer communication or report correction procedures.

## 1. Review initiation

| Field | Record |
|---|---|
| Review ID | |
| Triggering deviation / change / incident | |
| Date identified and timezone | |
| Review owner | |
| Independent technical reviewer | |
| Quality authority | |
| Application version(s) and commit SHA(s) | |
| Relevant method / specification revisions | |
| Relevant equipment / calibration period | |

**Reason for review:**  
**Known defect or changed condition:**  
**Potential impact on validity of results and reports:**  

## 2. Define the population

Define deterministic selection rules before reviewing records. Preserve query text, parameters, extraction timestamp, row count and checksum.

| Dimension | Selection rule / query | Period | Count | Evidence reference |
|---|---|---|---:|---|
| Samples / customer / lot | | | | |
| Test tasks / test stages | | | | |
| Import batches / source files | | | | |
| Measurements / observations | | | | |
| Equipment / calibration certificates | | | | |
| Method / specification revisions | | | | |
| Reports / revisions / deliveries | | | | |

Reconcile population counts with system totals and document exclusions. Include all potentially affected records; sampling may supplement but must not silently replace a feasible complete review.

## 3. Record-level technical review

| Record ID | Customer / sample / lot | Method revision | Equipment / calibration | Source file / raw record | Recalculation or comparison | Finding |
|---|---|---|---|---|---|---|
| | | | | | | |

For each affected result:
- preserve the original raw value and original file;
- identify the exact software, parser, method and specification versions used;
- independently recalculate where calculations may be affected;
- check units, rounding, missing values, limits, uncertainty and decision rule;
- compare original and recalculated values and explain every difference;
- determine whether the original conformity statement remains valid;
- do not rewrite history; record a linked correction, retest or reassessment event.

## 4. Report and customer impact

| Report ID / revision | Approval and delivery state | Impact finding | Required action | Customer communication reference |
|---|---|---|---|---|
| | | | | |

Possible dispositions, subject to approved procedure:
- no impact; retain report with documented rationale;
- issue corrected/revised report with explicit supersession and traceability;
- withdraw or invalidate report and notify affected recipient(s);
- request additional testing or customer-provided information;
- open a nonconformity/CAPA and assess downstream decisions.

Do not silently replace a previously issued report or alter its original artifact. Retain delivery evidence and link each correction or withdrawal to the superseded report version.

## 5. Risk and downstream decisions

Assess whether affected results may have been used for:
- customer product acceptance or rejection;
- reliability qualification or release;
- supplier or lot disposition;
- safety, regulatory or contractual decisions;
- further analysis, trend reports or management review.

**Severity and likelihood rationale:**  
**Potentially affected downstream decisions:**  
**Containment / hold required:**  
**Customer notification required:** Yes / No / Pending assessment  
**Reason and approval:**  

## 6. Actions and effectiveness

| Action | Type (correction / containment / CAPA / communication) | Owner | Due date | Evidence |
|---|---|---|---|---|
| | | | | |

Effectiveness criteria must be measurable, such as successful regression cases, no recurrence over a defined monitoring period, independently reconciled record population, or confirmed correction of all identified customer reports.

## 7. Independent review and closure

- [ ] Population selection is reproducible and reconciled.
- [ ] Original source data and report artifacts are preserved.
- [ ] Record-level review is complete or remaining scope is formally controlled.
- [ ] Calculations and decisions are independently verified where relevant.
- [ ] Customer and downstream impact is assessed.
- [ ] Required corrected reports, withdrawals or notifications are complete.
- [ ] Linked nonconformity/CAPA actions are tracked.
- [ ] Regression and revalidation requirements are met.
- [ ] Residual risk is accepted by the authorized quality authority.

**Disposition:** No impact / Correction required / Retest required / Report revision or withdrawal / Further investigation  
**Residual risk:**  
**Prepared by / date:**  
**Independent technical reviewer / date:**  
**Quality authority / date:**
