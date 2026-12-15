# 风险与机遇逾期行动分页

接口：`GET /api/laboratory-risk-opportunities/overdue/paged`

- 权限：`laboratory.risk.read`。
- 参数：`limit`（默认 100，范围 1–500）和 `offset`（默认 0，非负）。
- 仅返回状态为 identified、in_progress、ineffective，且计划完成时间早于当前时间的记录。
- 按计划完成时间升序、记录 ID 升序稳定排序；返回 `items`、`total`、`limit`、`offset`、`has_more`。
- `total` 为全部符合条件的记录数，不受分页限制。前端逐页加载，不再依赖固定 500 条上限。
- 原 `GET /overdue` 保留兼容；新页面使用分页接口。


## 责任人变更与追溯

开放状态的风险/机遇行动可通过 `POST /api/laboratory-risk-opportunities/{record_id}/reassign-owner` 变更责任人，提交 `owner_id`。新责任人必须是有效用户；已完成/已接受记录不可变更，同一责任人重复提交会被拒绝。接口在记录锁内更新责任人，并同时写入追加式 `owner_reassigned` 履历和独立审计事件，保存原责任人、新责任人及操作人。ORM 仅允许专用责任人变更路径修改 `owner_id`，不允许借此修改措施计划或初始评估。


## 逾期行动账龄与管理评审输入

`GET /api/laboratory-risk-opportunities/overdue/aging-summary` 提供只读汇总：逾期 1–7 天、8–30 天、超过 30 天的行动数量，以及按责任人汇总的逾期数量和最早期限。接口只做数据库聚合，不加载全部逾期明细；结果标记为管理评审输入，供管理评审讨论资源、升级措施和责任人履职情况。该汇总不自动判定责任人失职，也不替代管理评审决议。
