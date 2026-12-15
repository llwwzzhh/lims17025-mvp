# Optocoupler test-system import runbook

This procedure applies to the independent semiconductor testing laboratory workflow for optocoupler products. It covers exported test-system files; it does not assume ATE or automated test equipment is installed.

## 1. Prepare master data before importing

Confirm that the following records already exist and are current:

- Customer sample and its product association.
- IC product catalogue entry.
- Equipment record selected for the measurement.
- Controlled test method and the exact method revision.
- Approved optocoupler specification revision for the product.

The import preview records these references. A later change to sample, equipment, method, authorization, or specification status can cause commit-time revalidation to reject the batch.

## 2. Prepare the export file

Supported file extensions are `.csv`, `.xlsx`, and legacy `.xls`. The upload must be non-empty and no larger than 20 MiB.

The required semantic columns are:

| LIMS field | Meaning |
| --- | --- |
| `unit_identifier` | Individual device / unit identifier |
| `parameter_code` | Test parameter code |
| `measured_value` | Numeric measured result |
| `unit` | Measurement unit |

Optional mappings can include raw readings, test conditions, measurement timestamp, source verdict, and defined electrical / environmental condition fields. Do not silently rename or discard source columns in the original export.

For a new source-system layout, define an import template with a unique template code, source-system name, file format, and column mapping. The four required semantic fields must be mapped. Activate the template before using it for preview. A template's version and mapping digest are snapshotted into each batch, so later template edits do not rewrite historical import evidence.

## 3. Preview and validate

Call `POST /api/laboratory/optocoupler-tests/imports/preview` as a multipart form request. Supply:

- `file`: original CSV / XLSX / XLS export.
- `sample_id`, `product_id`, `equipment_id`.
- `method_document_id` and `method_version`.
- `specification_revision`.
- `column_mapping`: JSON object mapping LIMS semantic field names to exact source header labels, or `template_id` for an active template.

The preview creates a persisted import batch; it does not create final test records. Review the batch returned by the API and inspect every row's validity and error list. The import stores the original file bytes, original filename, file format, size, SHA-256 digest, source headers, column mapping, parsed rows, row count, and valid / invalid counts.

Do not edit the source file after preview. If any row is invalid, correct the source export or mapping and create a new preview batch. The system intentionally refuses to commit a partially valid batch.

## 4. Commit the batch

After confirming that every row is valid, call `POST /api/laboratory/optocoupler-tests/imports/{batch_id}/commit`.

At commit time the server rechecks source-file digest and size, parsed-row integrity, batch/template snapshot, current sample and product context, equipment and method status, authorization, approved specification revision, duplicate results, and retest constraints. Only a still-valid preview batch can be committed. A committed batch cannot be submitted again.

For a retest, select the original failed record during preview, provide a reason of at least 10 characters, and import exactly one result for the same device identifier and parameter. The retest must retain the original approved specification revision and have a measurement time no earlier than the original failure.

## 5. Preserve and retrieve original evidence

- List recent batches: `GET /api/laboratory/optocoupler-tests/imports`.
- Read a batch and its validation results: `GET /api/laboratory/optocoupler-tests/imports/{batch_id}`.
- Download the exact original export: `GET /api/laboratory/optocoupler-tests/imports/{batch_id}/source`.

The source-download response includes `X-Content-SHA256`. The server verifies the stored bytes against the recorded digest before returning them and audits the download. Keep the returned file with the batch identifier when exporting evidence for an audit or investigation.

## 6. Operational controls

1. Restrict preview / commit access to personnel with the relevant laboratory optocoupler test permissions; read access is separately controlled.
2. Never overwrite the original export to correct a result. Re-export or correct the source file and create a new preview batch.
3. Do not use a spreadsheet's displayed formatting as proof of the underlying numeric value; review parsed values and units in the preview.
4. Investigate duplicate-file and duplicate-device / parameter conflicts rather than bypassing them.
5. Retain the original export and batch record under the laboratory's approved record-retention and backup procedure.
6. Treat this runbook as an operational aid, not as evidence that the LIMS is validated for intended use. Complete the laboratory's approved system-validation protocol and user acceptance testing before controlled production use.

## 7. Personnel qualification and report decision traceability

- Each internal measurement record writes an append-only audit event containing the executor's personnel qualification snapshot captured at measurement time. The snapshot identifies the user, method code, applicable test scopes, active authorization and competence-assessment evidence, and capture time.
- Report preparation reads the immutable measurement audit events and embeds the matching personnel qualification snapshot into each report observation. Report preparation fails closed if the snapshot is missing or belongs to a different executor.
- Technical review and report approval each write an append-only signer snapshot into the corresponding audit event. It captures user ID, username, displayed name, active status, assigned roles, role names, and the permissions represented by those roles at the decision time.
- The report's technical_reviewed_by, technical_reviewed_at, approved_by, and approved_at fields remain the authoritative workflow references. The audit snapshots provide additional historical identity and authorization context; they do not replace controlled competence assessment, impartiality, independent review, or approval procedures.
- During an audit, compare the report observation's personnel qualification snapshot with the original test-record audit event, then inspect the separate technical-review and approval audit events. Do not infer a person's current qualification from a historical snapshot.

The report quality-traceability endpoint also reconciles each report version's persisted reviewer/approver IDs with the corresponding immutable audit events and signer snapshots. It returns the review and approval event evidence under `signer_traceability`; missing or mismatched signer identity/decision snapshots are surfaced as `attention_required` consistency warnings. This is a read-only integrity check and does not rewrite historical decisions.

## 8. Personnel qualification change impact review

- Use `GET /api/personnel-authorizations/{authorization_id}/qualification-impact` with `personnel.read` to review internal measurement records associated with a method authorization.
- The read-only review compares each immutable measurement-time qualification snapshot with authorization revocation/expiry, competence review-due time, and subsequent non-competent assessment events. It reports measurements captured at or after a relevant change and includes the reason and effective time.
- A measurement captured before a later revocation is not automatically classified as impacted. Historical snapshots and original measurement audit events are preserved; this endpoint never edits or invalidates test data or issued reports.
- Results marked as requiring human impact disposition must be assessed under the laboratory's approved nonconforming-work, risk, and report-correction procedures. The endpoint is an identification aid, not an automatic decision that a result is invalid.
- The endpoint currently examines up to the most recent 5,000 measurement and competence audit events. When `review_window_limited` is true, complete the impact review using the laboratory's controlled audit export and record the review scope; do not treat the returned list as exhaustive.

The same traceability response checks the signer's captured active status and effective role permissions (`reports.review` or `reports.approve`), and flags any report-author/reviewer/approver overlap or reviewer/approver overlap. These are historical evidence-integrity warnings; they supplement, but do not replace, the workflow's authorization and separation-of-duties guards at the time of the decision.


## 9. 实验室风险/机遇总体态势看板

风险/机遇工作区增加只读聚合接口 `GET /api/laboratory-risk-opportunities/dashboard-summary`。接口按数据库全量台账统计记录总数、风险/机遇分类、各生命周期状态、初始高风险、残余高风险及逾期行动数，不受普通台账列表最多 500 条的展示限制。高风险阈值采用可能性 × 影响程度 ≥ 15；看板仅用于识别和排序关注事项，不自动关闭风险、不替代独立评审，也不改变原始风险评分或审计履历。访问要求 `laboratory.risk.read`。


## 10. 风险/机遇履历分页与追溯

风险/机遇履历接口 `GET /api/laboratory-risk-opportunities/{record_id}/events` 支持 `limit` 和 `offset`，默认每页 100 条、单页最多 500 条，并返回 `total`、`has_more` 等分页信息。履历按创建时间及事件 ID 稳定升序排列；前端按需加载后续页，避免长期运行后一次性拉取全部历史造成页面卡顿。分页仅影响读取，不允许修改或删除既有事件；每条事件仍保留操作者、时间和原始事件详情。


## 11. 风险/机遇台账分页

风险/机遇台账新增 `GET /api/laboratory-risk-opportunities/paged`，支持 `record_type`、`status_filter`、`limit`、`offset` 筛选与分页，默认每页 100 条、单页最多 500 条。响应包含 `items`、全量匹配数 `total` 和 `has_more`。排序按创建时间倒序，并以记录 ID 作为稳定的次级排序键；前端按需追加下一页，避免台账超过 500 条后无法查看后续记录。原有列表接口保留兼容。
