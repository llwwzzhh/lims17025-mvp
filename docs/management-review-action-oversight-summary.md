# Management review action oversight summary

## Endpoint

`GET /api/quality-management/actions/oversight-summary`

Requires `laboratory.management_review.read`. The endpoint is read-only and is intended as an input to laboratory management review and routine follow-up.

## Response

- `as_of`: UTC timestamp used for all date-window calculations.
- `total_actions`: total action count across lifecycle states.
- `status_counts`: action counts grouped by status.
- `overdue_count`: open and in-progress actions with `due_at < as_of`.
- `due_within_30_days`: open and in-progress actions due from `as_of` through 30 days after it, inclusive.
- `overdue_by_owner`: owner-level overdue count and oldest overdue due date.
- `read_only` and `management_review_input`: explicit usage indicators.

All counts are database aggregates; the endpoint does not load the action register into application memory, change action state, or infer individual performance or culpability. Owner-level figures are follow-up indicators that require context during management review.

Closed and cancelled actions are included in lifecycle totals but excluded from overdue and due-soon calculations.

## Paginated action register endpoints

- `GET /api/quality-management/actions/paged`: supports optional `review_id` and `status_filter`, plus `limit` (default 100, maximum 500) and `offset`.
- `GET /api/quality-management/actions/overdue/paged`: supports `limit` and `offset` for open or in-progress actions past due.

Both endpoints return `items`, `total`, `limit`, `offset`, and `has_more`. Results use stable ordering by `due_at` ascending and then `id` ascending. The legacy list endpoints remain available for compatibility.

## Management review action traceability reconciliation

`GET /api/quality-management/actions/by-review/{review_id}/traceability`

Requires `laboratory.management_review.read`. Supports `limit` (default 100, maximum 500) and `offset`. It returns the selected review identity/status, its action page, and each action's immutable event sequence.

The read-only reconciliation checks:
- exactly one creation event exists and is the first event;
- the latest status-change event agrees with the current action status (or the action remains open with only its creation event);
- completed action evidence matches the evidence preserved in the completion event;
- cancelled actions have a cancellation reason in the latest event.

Each action is marked `consistent` or `attention_required`, with explicit warning codes. The endpoint never repairs or overwrites action records or events. A warning requires authorized human review and, where needed, a controlled quality record; it is not proof of misconduct.

## Historical risk/opportunity input for management review

`GET /api/quality-management/management-reviews/{review_id}/risk-input-snapshot`

Requires `laboratory.management_review.read`. The response reconstructs risk/opportunity state at the selected review's `period_end` using register creation, review, and owner-reassignment events. Events after the cutoff are excluded from the reconstructed status and owner. It returns counts by reconstructed status and process area, active risk count, high initial and residual risk counts (score >= 15), overdue active risk action count as of the review period end, and a per-record traceability result.

The endpoint is read-only and does not rewrite the risk register or the approved management review. Records without exactly one creation event are marked `attention_required`. The snapshot is a period-end reconstruction, not a separately signed/frozen management-review record; use the approved review's controlled records and audit trail for formal evidence retention. A warning requires human review.

## Internal audit inputs for management review

`GET /api/quality-management/management-reviews/{review_id}/audit-input-snapshot`

Requires `laboratory.management_review.read`. It lists internal audits completed within the management review period, summarizes finding classifications, and reconciles every minor/major NC finding code against its formal nonconformity link. Findings classified as conformity or observation do not require an NC link. Missing links are explicitly marked `attention_required`.

The source audit findings are immutable after completion. This endpoint is read-only and provides a period-filtered review input; it does not create or close nonconformities. The approved internal audit record and linked NC/CAPA evidence remain the controlled source records.

## Nonconformity and CAPA period event input

`GET /api/quality-management/management-reviews/{review_id}/nonconformity-capa-input`

Requires `laboratory.management_review.read`. Supports `limit` (1–500, default 100) and `offset`. It summarizes nonconformities created during the review period and the append-only NC event timeline within the period, grouped by event type. CAPA-related event counts include event types prefixed with `capa_` and designated escalation/rejection events. The event list includes the NC code, event type, structured details, actor and timestamp.

This is a read-only, period-bounded activity summary. It does not infer current NC/CAPA status from event counts and does not replace the individual NC/CAPA records or their evidence.

## Quality objective and KPI input

`GET /api/quality-management/management-reviews/{review_id}/quality-objectives-input`

Requires `laboratory.management_review.read`. It selects objectives whose defined periods overlap the management review period and includes only immutable measurements whose `measured_at` timestamps fall inside that review period. It reports target-met/target-missed counts, measurements requiring corrective action, and objectives without a measurement in the review window. Each measurement retains its objective snapshot, source reference, analysis and recorder.

This endpoint is read-only and does not recalculate or alter historical KPI measurements. Missing measurements are surfaced as a review input, not automatically treated as a failed target. For each measurement that missed its target or explicitly requires corrective action, the response also returns `corrective_action_traceability_status=linkage_not_recorded` and increments `corrective_action_traceability_attention_count`. Formal links are recorded through POST /api/quality-objectives/{objective_id}/measurements/{measurement_id}/nonconformity-links with a substantive rationale and an existing NC ID. The link is append-only, database-guarded, and audited. The review input returns linked NC codes and reports linkage_not_recorded only when a follow-up-triggering KPI measurement has no formal link. Measurements with no corrective follow-up trigger return `not_required`.

## KPI measurement to NC traceability

- POST /api/quality-objectives/{objective_id}/measurements/{measurement_id}/nonconformity-links creates a formal link to an existing nonconformity. It is available only for a measurement whose frozen target result is missed or whose corrective-action flag is set.
- GET /api/quality-objectives/{objective_id}/measurements/{measurement_id}/nonconformity-links returns immutable links, NC codes, linking actor, timestamp and rationale.
- Database constraints enforce measurement/NC/user references, require an active linking user and substantive rationale, and prohibit link updates or deletion. A measurement may link to more than one NC, but duplicate pairs are rejected.
- The management-review KPI input reconciles these links and distinguishes linked, linkage_not_recorded, result_unknown and not_required; a missing frozen target outcome is surfaced for manual review rather than treated as a successful or exempt result. It does not infer links from free-text descriptions.

## Approved management review evidence integrity

- Approval audit details now include a deterministic SHA-256 digest of the management review code, dates, participants, preparer, inputs, outputs, action items, conclusion and approval provenance.
- `GET /api/quality-management/management-reviews/{review_id}/evidence-integrity` verifies that exactly one immutable approval event exists, that the event actor and approval provenance match the review record, and that the current content digest matches the digest captured at approval.
- A missing, duplicated, mismatched or changed approval record returns `attention_required`; the endpoint is read-only and never repairs or rewrites the original review.
- The digest covers the approved review record itself. It does not replace the separate source traceability snapshots for audit, NC/CAPA, KPI and risk evidence.

- `corrective_action_traceability_attention_count` counts missing formal NC links separately from `measurement_outcome_attention_count`, which flags a missing/unknown frozen KPI target outcome. These are distinct review concerns and are not merged into one number.

## Approval-time source evidence bundle

- Before management review approval, the server captures period-bounded source inputs for quality objectives/KPI, internal audits, NC/CAPA events, and risk/opportunity state. NC/CAPA events are paged until the full event set is captured; incomplete pagination blocks approval.
- The immutable approval audit event stores a versioned manifest with capture timestamp, per-source SHA-256 digest, source record count and a bundle SHA-256 digest. The source payloads remain in their authoritative module records; the approval event stores integrity references rather than duplicating all source data.
- `GET /api/quality-management/management-reviews/{review_id}/evidence-integrity` reconstructs the same period-bounded source inputs and compares their current digests with the approval-time manifest. Later changes to source evidence are flagged as `attention_required`; the endpoint never rewrites the approval event.
- This manifest covers the four named source domains. The management review's own inputs, outputs, action items and approval provenance remain covered by the separate review-content digest.

- The evidence-integrity response also includes a separate current-state follow-up snapshot for post-approval management review actions: lifecycle counts, overdue count, event-history traceability warnings and action owners. This execution snapshot is deliberately not folded into the approval-time evidence digest because action records are created and progressed after approval.


## Additional management review inputs: customer feedback and personnel

- The approval-time source evidence bundle now also captures customer complaints and appeals received during the review period, together with complaint workflow events that occurred during that period. The snapshot includes complaint category/source, subject, linked sample/report identifiers, status at capture, and event actor/timestamp/transition evidence.
- The same bundle captures personnel competence assessments performed during the review period and authorizations whose effective periods overlap the review period. It includes method/test scope, assessment outcome, assessor, evidence reference, authorization issuer, validity boundaries and status at capture.
- Complaint event evidence is read from the append-only complaint timeline. Competence assessment records are append-only; authorization records retain revocation history. The snapshot is read-only and does not infer that current authorization status is necessarily the status at every historical point in the review period.
- These two source domains are included in the approval-time SHA-256 manifest and are reconstructed during evidence-integrity checks. Missing or changed records therefore change the relevant source digest and are surfaced as an integrity attention.
- The frontend lists every source name and record count returned by the manifest, so newly added evidence domains appear without hard-coded per-source rendering.


## External-provider and equipment-resource inputs

- The approval-time manifest additionally covers external provider qualification and re-evaluation records: providers created by the review-period end and provider evaluations performed during the review period. The snapshot includes provider risk/category/scope, status at capture, suspension evidence, evaluation outcome, criteria summary, evaluator, and next review date.
- Equipment resource evidence includes the equipment register at capture plus calibration, intermediate-check and maintenance records performed during the review period. It summarizes equipment status, calibration validity, adverse calibration results, failed/conditional checks, and maintenance history.
- These are separate source domains in the same versioned SHA-256 bundle and are re-read during evidence-integrity verification. The snapshot is read-only; it does not rewrite equipment/provider records or infer a historic status from today's mutable status field.
- The current source bundle therefore covers eight implemented domains: quality objectives/KPI, internal audits, NC/CAPA, risks/opportunities, customer complaints/feedback, personnel competence/authorization, external providers, and equipment resources.


## Measurement and result-validity inputs

- The management review bundle now includes optocoupler measurement records performed during the review period, preserving sample/task, parameter, measured value, limits, verdict, failure category, equipment, method/specification revision, import batch and original source-file row references.
- Reliability-study inputs include studies opened by the review-period end, observations and lifecycle events recorded during the period, and reliability report snapshots created during the period. Outcome summaries distinguish failed observations and preserve the original study/report identifiers.
- Outsourced test-result submissions received during the period and their independent acceptance/rejection reviews performed during the period are captured with provider/task/report identifiers, report date, file SHA-256, review decision, reviewer and review timestamp.
- This source domain supports management review of result validity and external result acceptance. It does not replace technical review of individual measurements or infer proficiency-testing/interlaboratory-comparison participation where no dedicated record type exists.
- The resulting measurement_and_result_validity source digest is stored alongside the other management review sources and recalculated during integrity verification.


## Impartiality and confidentiality inputs

- Management review source evidence also captures the impartiality-risk register through the review-period end, including category, activity scope, risk source, affected party, inherent/residual scores, owner and latest review decision.
- Applicable confidentiality records are included when created and effective by the review-period end and not expired before the period began. The snapshot preserves record type, scope, effective/expiry dates and approval provenance.
- Impartiality-risk and confidentiality create/review audit entries are append-only. The management review snapshot reconstructs each record's status through the review-period end from those audit events and separately displays the current status at approval-time capture. Missing creation audit evidence is flagged for investigation.
- The full management review evidence bundle now covers sixteen source domains: KPI, internal audits, NC/CAPA, risk/opportunity, complaints/feedback, personnel competence/authorization, external providers, equipment resources, measurement/result validity, impartiality/confidentiality, external accreditation/customer assessments, approved technical scope/capability revisions, laboratory environmental conditions, measurement uncertainty assessments, method validation/change-impact control, and sample/testing workload and service-volume trends.


- All added source collections are loaded in deterministic pages of up to 500 records. The loader continues until the final partial page, preventing silent truncation at a fixed result limit. The evidence manifest counts all top-level record collections, including separate event timelines and related records.


## External accreditation and customer assessments

- Added a dedicated external-assessment register for accreditation-body, regulatory and customer assessments. Records capture the assessing organization, assessment reference/date, scope, criteria, outcome, summary and structured findings.
- Assessment records, their lifecycle evidence and finding-to-NC links are immutable. Major/minor nonconformity findings must be linked to formal laboratory NC records; the traceability endpoint lists missing links and linked NC identifiers.
- Management review approval evidence now includes external assessments conducted during the review period, their recorded/finding-link events, and the NC links established by the review-period end. Missing assessment-record events or missing formal NC links trigger attention_required.
- This is distinct from external provider qualification and outsourced test-result review; it records external evaluation of the laboratory itself.


## Impartiality and confidentiality governance inputs

- Management review now includes impartiality risk assessments and confidentiality commitments effective during the review period. The snapshot preserves scope, risk category/source, inherent score, owner, confidentiality record type/scope and effective/expiry boundaries.
- Period-end state is reconstructed from the append-only audit log, using the recorded create/review events and the decision/residual-score details. Events after the review-period end are excluded, even if the mutable ORM row currently shows a later status.
- Missing or duplicate creation audit events are flagged as traceability exceptions. The snapshot separately reports event counts and status counts at the review-period end.
- The current ORM status is displayed only as capture-time context; the reconstructed period-end status is explicitly identified. No historical status is inferred from today's mutable row.
- Governance records are included in the same approval-time SHA-256 source manifest and re-read for subsequent integrity checks.


## Technical scope and capability inputs

- The approval-time source bundle includes all technical scope revisions created by the management-review period end, including product family, test stage, test item/parameter, controlled method document/version, range, unit, facility, uncertainty, decision rule, and change reason.
- The period-end status is reconstructed from immutable audit events: draft creation, independent approval, and later revision approvals that supersede earlier scope IDs. Approvals after the review-period cutoff are excluded.
- Missing creation or required approval audit events are flagged. The snapshot distinguishes active, draft and superseded scope revisions as of period end from the mutable current status shown only for comparison.
- This gives management review visibility of capability additions, changes and superseded scope, without implying that the internal scope register is an accreditation scope.


## Laboratory environmental-condition inputs

- The approval-time source bundle includes environmental limits effective during the review period and manual monitoring readings taken within the period. The snapshot records location, parameter, units, approved range, effective period, method reference, measurement time/value, instrument reference and within-limit status.
- Environmental excursions are counted and their linked formal nonconformity identifiers are preserved for management review. Limit creation/review and reading-record audit events are reconciled; missing audit records raise a source traceability exception.
- The period-end limit approval state is reconstructed from audit events, not inferred from the mutable current ORM status. Environmental readings remain append-only and the snapshot is read-only.
- The source also includes the formal environmental-impact-assessment review events linked to excursion nonconformities, with outcome, affected task/usage references, reviewer and timestamp. Events after the review cutoff are excluded. This supports review of environmental suitability and impact on result validity; it does not replace the separate technical impact assessment for each excursion.


## Measurement uncertainty inputs

- Management review now includes measurement uncertainty budgets created by the review-period end, preserving the validated method link, measurand, measurement range/unit, budget components, combined standard uncertainty, coverage factor, expanded uncertainty, effective degrees of freedom, confidence level and decision rule.
- Approval/rejection/needs-action outcomes are reconstructed from immutable audit events through the review-period cutoff. Assessments requiring further action and rejected assessments are separately counted.
- Missing creation or required review audit evidence is surfaced as a source traceability exception. The current row status is shown only as capture-time context and is not substituted for the reconstructed period-end state.


## Method validation and method-change control inputs

- The review-period bundle includes method validation and verification records for the controlled method version, intended use, product family, test stage, characteristics, acceptance criteria, protocol and evidence references.
- It also includes controlled method-change impact assessments, source/target method versions, technical change details, affected templates/tasks/reports, impact evaluation, reviewer disposition and application events.
- Period-end statuses are reconstructed from the audit log; method-change application events are retained separately. Revalidation-required, retest-required and method-withdrawal dispositions are summarized for management review.
- Missing create/review audit records are surfaced as traceability exceptions. Records and events after the review cutoff are excluded.


## Sample and testing workload trends

- Management review captures samples received during the review period, total units received, and counts/quantities grouped by product model. This supports review of changes in work volume and product mix for the optocoupler laboratory.
- Task lifecycle audit events during the period are summarized for task creation, start, completion, cancellation, execution holds/resumptions and reassignment.
- Sample creation audit records are reconciled with received sample identities; missing creation events and malformed task actor/identity references raise a traceability exception.
- Activity is period-bounded and the source snapshot is read-only. The volume metrics complement, rather than replace, KPI and quality-objective measurements.
