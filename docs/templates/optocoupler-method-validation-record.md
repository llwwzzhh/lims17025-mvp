# Optocoupler method verification / validation and calculation confirmation record

**Template only — no results are pre-populated.** Use the laboratory's approved method and actual traceable measurement data. Do not substitute example values, generate fictitious signatures, or backdate records. This template does not itself establish method validity or accreditation.

## 1. Record control

| Field | Actual approved value |
|---|---|
| Record ID / revision | __________ |
| Product family / model / package | __________ |
| Test method ID / revision / effective date | __________ |
| Customer specification ID / revision | __________ |
| Intended use and measurement range | __________ |
| Laboratory location / environmental conditions | __________ |
| Validation protocol / change request | __________ |
| Execution dates | __________ |
| Raw data file IDs / SHA-256 | __________ |
| Equipment IDs / calibration certificate IDs | __________ |
| Software release / calculation workbook revision | __________ |
| Test operator / competence authorization | __________ |
| Independent technical reviewer | __________ |

## 2. Method status and intended-use assessment

- Method source: ☐ Standard method ☐ Published method ☐ Customer method ☐ Laboratory-developed method ☐ Modified method
- Is the method within the laboratory's approved scope? ☐ Yes ☐ No ☐ Pending assessment
- Is verification sufficient, or is validation required? Explain based on method type, modification and intended use: ______________________________
- Measurand definition, operating conditions, test points, range and reportable units: ______________________________
- Applicable product family/package and exclusions: ______________________________
- Critical method parameters and controls: ______________________________
- Acceptance criteria source and revision: ______________________________
- Decision rule for conformity statement and risk of false acceptance/rejection: ______________________________

## 3. Equipment and metrological traceability

| Instrument / standard | Asset ID | Calibration certificate / traceability reference | Validity / range | Uncertainty / correction | Suitability decision |
|---|---|---|---|---|---|
| Source / meter for LED forward current | __________ | __________ | __________ | __________ | __________ |
| Collector-current measurement instrument | __________ | __________ | __________ | __________ | __________ |
| Voltage source / measurement | __________ | __________ | __________ | __________ | __________ |
| Temperature measurement / chamber | __________ | __________ | __________ | __________ | __________ |
| Reference device / standard (if used) | __________ | __________ | __________ | __________ | __________ |

Record intermediate checks, warm-up, fixtures, wiring, shielding, compliance limits, instrument settings and environmental conditions: ______________________________

## 4. Raw measurement record (actual values only)

| Run ID | Device / unit ID | IF setpoint | IF actual + unit | VCE actual + unit | IC actual + unit | Temperature + unit | Time | Operator | Raw source evidence |
|---|---|---|---|---|---|---|---|---|---|
| __________ | __________ | __________ | __________ | __________ | __________ | __________ | __________ | __________ | __________ |
| __________ | __________ | __________ | __________ | __________ | __________ | __________ | __________ | __________ | __________ |
| __________ | __________ | __________ | __________ | __________ | __________ | __________ | __________ | __________ | __________ |
| __________ | __________ | __________ | __________ | __________ | __________ | __________ | __________ | __________ | __________ |

Attach original instrument exports and retain source filename, hash, worksheet/row or source line, import mapping revision and LIMS import batch ID. Never replace the raw export with a manually edited spreadsheet.

## 5. Calculation confirmation

Use only the formula and conditions specified by the approved method. For the common CTR definition, where applicable:

[
CTR(%) = \frac{I_C}{I_F} \times 100
]

This expression is not permission to ignore the method's specified VCE, IF, temperature, timing, pulse/steady-state conditions, polarity, settling, corrections or units. Confirm that numerator and denominator use compatible units and the method's prescribed operating point.

| Check | Actual calculation / evidence |
|---|---|
| Approved formula and method clause | __________ |
| Unit normalization and conversions | __________ |
| Correction factors / calibration corrections | __________ |
| Rounding / significant digits rule | __________ |
| Independent calculation method (separate workbook/script/person) | __________ |
| LIMS result and independently calculated result | __________ |
| Absolute / relative difference | __________ |
| Tolerance / acceptance criterion and source | __________ |
| Boundary / near-limit test cases | __________ |
| Overflow, zero denominator, missing unit and invalid value tests | __________ |
| Decision rule implementation / software test reference | __________ |

Do not pre-fill expected results. Independently calculate the expected result from actual raw values, record the calculation trail, and have a second competent person verify it.

## 6. Verification / validation characteristics

Select only characteristics relevant to the intended use and method. Define protocol, acceptance criterion and actual evidence before execution.

| Characteristic | Design / levels / replicates | Acceptance criterion and source | Actual result / evidence | Pass / fail / N/A rationale |
|---|---|---|---|---|
| Repeatability | __________ | __________ | __________ | __________ |
| Intermediate precision / reproducibility | __________ | __________ | __________ | __________ |
| Bias / trueness / reference comparison | __________ | __________ | __________ | __________ |
| Linearity / working range | __________ | __________ | __________ | __________ |
| Selectivity / interference | __________ | __________ | __________ | __________ |
| Stability / drift | __________ | __________ | __________ | __________ |
| Robustness / ruggedness | __________ | __________ | __________ | __________ |
| Detection / quantification limit (if relevant) | __________ | __________ | __________ | __________ |
| Measurement uncertainty | __________ | __________ | __________ | __________ |
| Data integrity / software calculation | __________ | __________ | __________ | __________ |

## 7. Measurement uncertainty budget (where required)

Define the measurand model and include relevant input quantities, sensitivity coefficients, distributions, degrees of freedom and correlations. Use actual calibration certificates, resolution, repeatability data, reference data and environmental effects. Do not invent uncertainty values.

| Source | Type A / B | Distribution | Standard uncertainty | Sensitivity coefficient | Contribution | Evidence / certificate |
|---|---|---|---|---|---|---|
| IF measurement | __________ | __________ | __________ | __________ | __________ | __________ |
| IC measurement | __________ | __________ | __________ | __________ | __________ | __________ |
| Voltage / operating point | __________ | __________ | __________ | __________ | __________ | __________ |
| Temperature | __________ | __________ | __________ | __________ | __________ | __________ |
| Repeatability | __________ | __________ | __________ | __________ | __________ | __________ |
| Reference / calibration | __________ | __________ | __________ | __________ | __________ | __________ |
| Other relevant effects | __________ | __________ | __________ | __________ | __________ | __________ |

Combined standard uncertainty: __________

Coverage factor / effective degrees of freedom / coverage probability: __________

Expanded uncertainty and reporting format: __________

Correlation assumptions and rationale: __________

## 8. Deviations, failures and impact assessment

| Deviation / NC ID | Affected run / data / product scope | Containment | Root cause | Corrective action | Retest / revalidation evidence | Independent closure |
|---|---|---|---|---|---|---|
| __________ | __________ | __________ | __________ | __________ | __________ | __________ |

Assess impact on results already issued, prior product families, method versions, equipment status, customer notifications and report corrections: ______________________________

## 9. Conclusion and authorization

Conclusion must state the exact method revision, product family, parameter, operating range and intended use supported by actual evidence, plus exclusions and restrictions. Do not state “validated” if required criteria were not executed or failed.

| Role | Name / signature | Date | Decision / scope / restrictions |
|---|---|---|---|
| Test executor | ____________________ | __________ | ____________________ |
| Technical reviewer (independent) | ____________________ | __________ | ____________________ |
| Technical manager | ____________________ | __________ | ____________________ |
| Quality manager (where required) | ____________________ | __________ | ____________________ |

Decision: ☐ Verified for defined use ☐ Validated for defined use ☐ Conditional / restricted ☐ Not approved

Next review trigger / periodic review date: ____________________

## 10. Evidence index

| Evidence ID | File / record ID | SHA-256 / immutable reference | Source system / equipment | Custodian / retention class |
|---|---|---|---|---|
| __________ | __________ | __________ | __________ | __________ |
| __________ | __________ | __________ | __________ | __________ |
| __________ | __________ | __________ | __________ | __________ |
