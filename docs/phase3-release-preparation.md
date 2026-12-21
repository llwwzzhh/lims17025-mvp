# 第三阶段·发布准备审查（仅准备，不合并）

## 当前基线
- 目标分支：`feature/enterprise-lims-iso17025`
- 本轮审查证据基线：`a2bd64e0b7edebaac2c7f19c78c268db2805f008`
- main 基线：`2edc1237cd5a78ff61d0373a5a7ba987fa85ce90`
- GitHub compare（本轮审查时）：`diverged`；feature ahead 5,229、behind 6；merge base `7cc71524f894cf49c010bb8f48f0ce830409f6ea`。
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
- Latest complete CI at evidence baseline: run `50719119570`, Backend / Frontend / Containers all success on `a2bd64e0b7edebaac2c7f19c78c268db2805f008`.
- Frontend npm ci, npm audit (0 vulnerabilities), tests and production build passed.
- Container build, isolated Windows one-click startup, initialization wizard and template copy passed. Synthetic full business acceptance passed: 13 tests, 0 failures, 0 errors, 0 skipped; all 8 business workflow groups PASS. Database/attachment restore passed with 132 tables and 5 files SHA-256 verified. Evidence artifact `17403332456` contains summary.json, business-steps.json, JUnit XML, database dump, attachment archive and restore summary.
- Real production host/TLS/firewall, off-site provider and witnessed restore, real method-validation data, equipment certificates, field acceptance, training/authorization and quality approval remain organization-owned gates.

### Merge safety
- This PR is for review only. Do not merge until the owner explicitly approves.
- The feature branch and main have diverged (feature ahead 5,191 / behind 6 at baseline). Resolve and test main-only changes in a dedicated approved integration activity. Do not force-push or modify main as part of this preparation.

## 合并前检查清单
- [ ] Owner approves merge and release candidate/version policy.
- [ ] Re-fetch main and feature refs; recalculate merge base, ahead/behind and full file conflict list immediately before integration.
- [ ] Review all six main-only commits and every overlapping file; resolve conflicts only on a dedicated integration branch/feature branch after approval.
- [ ] Preserve main baseline and protect audit history; no force push.
- [ ] Recheck final feature SHA and all required Backend/Frontend/Containers jobs success on that exact SHA (the current evidence baseline a2bd64e0... passed CI 50719119570).
- [ ] Confirm migrations from baseline, upgrade/rollback and backup/restore evidence.
- [ ] Confirm no secrets, production data, real customer records or synthetic demonstration records are mixed.
- [ ] Approve version/tag, changelog, deployment and rollback plan.
- [ ] Complete real-site TLS/firewall/secrets/backup restore and quality sign-off gates.
- [ ] Review PR diff, required reviewers, branch protection and license/security findings.
- [ ] Only merge after explicit owner approval.

## 冲突风险初判
Risk: HIGH / unresolved. The compare endpoint reports divergence and six main-only commits. Its file list is a large branch delta and is not a substitute for a three-way merge conflict simulation. This document does not claim conflict-free integration. No merge was performed.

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
- main 仍未改动、未合并。compare 为 diverged，behind 6；未做 merge conflict simulation，不能宣称可直接无冲突合并。
