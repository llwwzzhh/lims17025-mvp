# 风险与机遇逾期行动分页

接口：`GET /api/laboratory-risk-opportunities/overdue/paged`

- 权限：`laboratory.risk.read`。
- 参数：`limit`（默认 100，范围 1–500）和 `offset`（默认 0，非负）。
- 仅返回状态为 identified、in_progress、ineffective，且计划完成时间早于当前时间的记录。
- 按计划完成时间升序、记录 ID 升序稳定排序；返回 `items`、`total`、`limit`、`offset`、`has_more`。
- `total` 为全部符合条件的记录数，不受分页限制。前端逐页加载，不再依赖固定 500 条上限。
- 原 `GET /overdue` 保留兼容；新页面使用分页接口。
