# 第三阶段·发布准备审查（仅准备，不合并）

## 当前基线
- 目标分支：`feature/enterprise-lims-iso17025`
- 本轮审查证据基线：`f0d20a2f80de0dcb20e9f1694c5f94895c27f7f5`
- main 基线：`2edc1237cd5a78ff61d0373a5a7ba987fa85ce90`
- GitHub compare（本轮审查时）：`diverged`；feature ahead 5,231、behind 6；merge base `7cc71524f894cf49c010bb8f48f0ce830409f6ea`。
- 此比较结果不是可合并证明。main 独有提交和冲突必须在用户批准合并后另行审查/解决；本阶段禁止 merge、rebase main、push main 或改写 main。

## 决策建议（非最终发布授权）
- 建议候选版本：`0.2.0-rc.1`。当前前端 package manifest 仍为 `0.1.0`；候选版本只用于发布准备记录，不在本次改变运行时版本，待组织批准发布编号及版本策略后再统一打 tag。
- 发布状态：Release Candidate / internal pilot only；不是 CNAS 认可声明，也不是 ISO/IEC 17025 符合性认证。
- 适用范围：独立半导体检测实验室，光电耦合器终检、可靠性、FA、电性、封装及相关质量流程；不假设存在 ATE 或自动化设备。

## PR 标题建议
feat(lims): deliver independent semiconductor laboratory LIMS and ISO/IEC 17025 workflows

## PR 描述（复制使用）
### Summary
- Deliver an independent semiconductor laboratory LIMS and ISO/IEC 17025 quality workflow foundation, with optocoupler final/reliability/FA/electrical/package coverage.
- Add traceable Excel/XLS/XLSX/CSV test-result ingestion, reviewable calculations, controlled report lifecycle, quality events, equipment/personnel and audit workflows.
- Add operating, deployment, backup, security, training, method-validation, field-acceptance and release-approval documentation.
- Lock frontend dependencies with committed package-lock.json; CI and frontend container use npm ci.

### Validation
- Latest complete CI at evidence baseline: run `50719594395`, Backend / Frontend / Containers all success on `f0d20a2f80de0dcb20e9f1694c5f94895c27f7f5`.
- Frontend npm ci, npm audit (0 vulnerabilities), tests and production build passed.
- Container build, isolated Windows one-click startup, initialization wizard and template copy passed. Synthetic full business acceptance passed: 13 tests, 0 failures, 0 errors, 0 skipped; all 8 business workflow groups PASS. Database/attachment restore passed with 132 tables and 5 files SHA-256 verified. Final evidence artifact `17403048555` from run `50719594395` is tied to the exact head SHA `f0d20a2f80de0dcb20e9f1694c5f94895c27f7f5`.
- Real production host/TLS/firewall, off-site provider and witnessed restore, real method-validation data, equipment certificates, field acceptance, training/authorization and quality approval remain organization-owned gates.

### Merge safety
- This PR is for review only. Do not merge until the owner explicitly approves.
- The feature branch and main have diverged (feature ahead 5,191 / behind 6 at baseline). Resolve and test main-only changes in a dedicated approved integration activity. Do not force-push or modify main as part of this preparation.

## 合并前检查清单
- [ ] Owner approves merge and release candidate/version policy.
- [x] Re-fetch main and feature refs; recalculate merge base and ahead/behind. GitHub Draft PR #3 read-only simulation returned `mergeable=false`, `mergeable_state=dirty`; PR closed unmerged. Recalculate immediately before any future integration.
- [x] Review all six main-only commits and every overlapping file; see `docs/phase3-main-only-commit-merge-audit.md`. Four add/add conflicts are confirmed by GitHub mergeability simulation.
- [ ] Preserve main baseline and protect audit history; no force push.
- [ ] Recheck final feature SHA and all required Backend/Frontend/Containers jobs success on that exact SHA (the current evidence baseline a2bd64e0... passed CI 50719119570).
- [ ] Confirm migrations from baseline, upgrade/rollback and backup/restore evidence.
- [ ] Confirm no secrets, production data, real customer records or synthetic demonstration records are mixed.
- [ ] Approve version/tag, changelog, deployment and rollback plan.
- [ ] Complete real-site TLS/firewall/secrets/backup restore and quality sign-off gates.
- [ ] Review PR diff, required reviewers, branch protection and license/security findings.
- [ ] Only merge after explicit owner approval.

## 冲突风险结论
Risk: HIGH / unresolved. GitHub server-side read-only mergeability simulation (Draft PR #3) returned `mergeable=false`, `mergeable_state=dirty`. Four add/add conflicts are identified in `backend/app/api/semiconductor_quality.py`, `backend/tests/test_semiconductor_quality_validation.py`, `frontend/src/ExternalProvidersWorkspace.tsx`, and `backend/migrations/versions/0234_quality_objective_approval_lifecycle.py`. The exact six main-only commits, path-level review and resolution guidance are recorded in `docs/phase3-main-only-commit-merge-audit.md`. No merge was performed.

## 变更日志（候选）
- Added independent laboratory workflows for sample intake, optocoupler test lifecycle, reliability/FA/electrical/package evidence, report revision/delivery/appeals, equipment/personnel, nonconformity/CAPA and management review.
- Added import validation and original-file traceability for test-system exports.
- Added security hardening, dependency audit and deterministic frontend dependency installation.
- Added operating manuals, production/backup runbooks, method-validation/training/approval templates and field-acceptance protocol.
- Validation is automated where indicated by CI; real laboratory and production acceptance remains outstanding.

## 2026-12-21 第三阶段续推核对补充

- 试用部署补缺：Windows 启动器普通试用/演示配置隔离、回环绑定、强随机独立密钥和真实 Compose 启动由 CI 覆盖；初始化向导在同一 Compose 生命周期中完成 API readiness、管理员创建路径的后端测试、四类模板生成/复制。
- 初始化收口：新增 PowerShell 首次初始化向导；管理员密码策略为至少 12 位、至少三类字符且不得包含用户名；没有默认弱口令；四类主数据 Excel 模板不自动写入数据库。
- 合成数据隔离：演示数据使用 DEMO- 标识、单独 demo 数据库/项目/卷；试用验收只允许 loopback 且数据库名明确为 trial/e2e/test。
- 验收证据：runner 在成功或失败退出时均生成机器可读 summary；CI 上传步骤使用 always()，失败时保留 JUnit、业务步骤 JSON 和 summary。
- 业务全流程证据：13 tests passed；8 个端到端业务阶段全部 PASS；数据库 132 张表及附件 5 个文件 SHA-256 对照恢复成功。所有记录均为合成试用数据，不能替代真实实验室方法验证、人员授权、现场验收或 CNAS 认可。
- （历史记录，已由 2026-12-21 合并记录取代）当时 main 未合并；随后经只读模拟识别四个 add/add 冲突。


## 2026-12-21 最终 main 独有提交审查与只读模拟

- 已逐个审查 main 独有的六个完整提交哈希、标题、文件及发布影响，详见 `docs/phase3-main-only-commit-merge-audit.md`。
- GitHub Draft PR #3 是合并前只读冲突模拟，返回 `mergeable=false` / `dirty` 并关闭未合并；用户随后明确批准正式合并，见下方合并结果。
- 四个 add/add 冲突已按用户批准全部保留 feature 版本，并通过 main 合并后完整 CI。
- 最终验收证据已从最终 CI run 50719594395 重新下载：artifact 17403048555，head SHA 与最终审查基线一致；13/13、8/8 阶段 PASS、132 张表和 5 个附件 SHA-256 比较通过。下载包 SHA-256：`8eebd1b1d3038af22dbdd2ef15357e2b079ab1c4d529f5847fe854839c530779`。
- 所有试用数据均标记为合成数据，不代表真实实验室记录。


## 2026-12-21 合并完成与 main 验证结果

- 正式 merge commit：`3a9fead26fa7f74e4db179de61987c32ab203123`，双父节点为原 main `2edc1237cd5a78ff61d0373a5a7ba987fa85ce90` 和 feature `e095672815f9fa5164934c4d1739b40bec10eddf`。没有 force push 或历史改写。
- 四个 add/add 冲突全部保留 feature 版本；其他 main 独有改动经六项提交逐个核查，无额外净改动文件被丢弃。
- CI 工作流增加 main push 触发后，提交 `0aa9feb66ccf09277de159ffe7e0aa430e43ec04` 触发 CI run `50722192056`：Backend / Frontend / Containers 全部 success。
- 合并后完整试用验收：13/13 tests PASS、8/8 业务阶段 PASS、132 张表恢复比较 PASS、5 个附件 SHA-256 一致；Artifact `17405460800`，证据 ZIP SHA-256 `dd1b872505f6aa971e2d4b57d3e2b846453120dbc3d81a0d6ca0b00d81bef419`。
- Frontend 当前 package version 为 `0.1.0`。未发现统一发布标签/变更日志策略，故本轮不擅自改版本号或创建 release tag；本文件和 main-only audit 已记录合并与验证说明。
- 真实生产主机/TLS/防火墙/密钥、真实实验室主数据/方法确认/设备校准/人员能力授权、现场见证恢复和质量负责人批准仍需线下完成。
