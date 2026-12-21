# 第三阶段·发布准备审查（仅准备，不合并）

## 当前基线
- 目标分支：`feature/enterprise-lims-iso17025`
- 审查基线：`7b57f8c5a290ac1e46cdbcac34177cdea1609506`
- main 基线：`2edc1237cd5a78ff61d0373a5a7ba987fa85ce90`
- GitHub compare：`diverged`；feature ahead 5,191、behind 6；merge base `7cc71524f894cf49c010bb8f48f0ce830409f6ea`。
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
- Latest feature-branch CI at review baseline: Backend, Frontend and Containers success (run 50716427202).
- Frontend npm ci, npm audit (0 vulnerabilities), tests and production build passed.
- Container image build and one-click trial startup passed; full synthetic E2E acceptance passed (8 passed, 0 skipped); step-by-step workflow evidence passed; full business database and attachment restore passed (132 tables and 5 files SHA-256 checked); frontend keyboard-row accessibility tests passed; acceptance evidence artifact `17402712152` records 8 passed / 0 skipped and successful 132-table / 5-file restore.
- Real production host/TLS/firewall, off-site provider and witnessed restore, real method-validation data, equipment certificates, field acceptance, training/authorization and quality approval remain organization-owned gates.

### Merge safety
- This PR is for review only. Do not merge until the owner explicitly approves.
- The feature branch and main have diverged (feature ahead 5,191 / behind 6 at baseline). Resolve and test main-only changes in a dedicated approved integration activity. Do not force-push or modify main as part of this preparation.

## 合并前检查清单
- [ ] Owner approves merge and release candidate/version policy.
- [ ] Re-fetch main and feature refs; recalculate merge base, ahead/behind and full file conflict list immediately before integration.
- [ ] Review all six main-only commits and every overlapping file; resolve conflicts only on a dedicated integration branch/feature branch after approval.
- [ ] Preserve main baseline and protect audit history; no force push.
- [ ] Confirm final feature SHA and all required Backend/Frontend/Containers jobs success on that exact SHA.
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
