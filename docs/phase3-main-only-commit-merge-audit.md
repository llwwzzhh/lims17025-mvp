# main 独有提交审查与只读冲突模拟

审查日期：2026-12-21  
目标分支：`feature/enterprise-lims-iso17025`  
feature HEAD（审查基线）：`f0d20a2f80de0dcb20e9f1694c5f94895c27f7f5`  
main HEAD：`2edc1237cd5a78ff61d0373a5a7ba987fa85ce90`  
共同祖先：`7cc71524f894cf49c010bb8f48f0ce830409f6ea`

## 1. main 独有的六个提交

按 main 从共同祖先到当前 HEAD 的顺序：

| 完整提交哈希 | 标题 | 直接改动文件 | 对 feature / 发布的影响 |
|---|---|---|---|
| `cb5c187cf6d18069e521edea1554922f5ec53144` | Prevent failed package inspections from being accepted | `backend/app/api/semiconductor_quality.py` | 对封装检验失败处置增加拒绝 accept/use_as_is 的校验。feature 同路径已有更完整实现：除禁止 accept/use_as_is 外，还要求 defect_code 和证据引用/结构化检验数据；应保留 feature 版本，不能用 main 较弱版本覆盖。 |
| `39ef6c5645af90eafa24babcc855d9b360052556` | Test package inspection disposition safeguards | `backend/tests/test_semiconductor_quality_validation.py` | 增加封装检验处置验证测试。feature 同路径测试集更完整，已有失败处置、缺陷代码和证据要求测试；合并审查时保留 feature 测试并确认 main 的断言被覆盖。 |
| `14f4618ef95642ce3c9c2725c3f4239054fbf55c` | Add external provider control workspace | `frontend/src/ExternalProvidersWorkspace.tsx` | 增加外部服务商工作区。feature 同路径包含服务商绩效、复发分析、分页复评预警等更完整能力；保留 feature 版本，并人工确认 main 独有的交互/表单修正是否已被涵盖。 |
| `4f5c55c795656c3f0dba1210c2e9295b7291d48f` | Stream archived report integrity verification | `backend/app/api/external_test_results.py` | 曾添加外部报告归档完整性流式验证。随后 main 的提交 50a3ebc 将该文件完整删除；在 main 最终树中该路径不存在。feature 仍有该文件。main 最终净状态不要求删除 feature 文件；需保留 feature 版本及其流式/哈希完整性能力。 |
| `50a3ebcffab02d567c0bd087351c9557afd2a3c1` | Revert unintended file addition on main | `backend/app/api/external_test_results.py` | 撤销上一个提交新增文件；与 4f5c55c 配对后 main 最终树对此路径无变更。不要把中间提交误当作 main 最终应删除该功能。 |
| `2edc1237cd5a78ff61d0373a5a7ba987fa85ce90` | fix: enforce draft-only quality objective inserts in database | `backend/migrations/versions/0234_quality_objective_approval_lifecycle.py` | 新增质量目标独立批准生命周期数据库迁移。feature 同路径存在同 revision 的迁移，内容不同；必须保留并人工核对 feature 的增强条件（包括批准时间不得晚于当前时间），不能把两个同 revision 文件重复串接。 |

## 2. 正式只读合并冲突模拟

- 使用 GitHub 创建临时 Draft PR #3 仅触发 GitHub 对当前两个分支计算 mergeability；未执行 merge、未生成 merge commit、未改写或推送 main。
- PR 比较基线：base main `2edc1237cd5a78ff61d0373a5a7ba987fa85ce90`；head feature `f0d20a2f80de0dcb20e9f1694c5f94895c27f7f5`。
- GitHub 返回 `mergeable=false`、`mergeable_state=dirty`，因此正式判定为存在冲突，不是“无冲突”。
- PR #3 在取得 mergeability 结果后关闭，状态 closed、merged=false；没有合并。
- 本运行环境无法直接连接 github.com 执行本地 `git merge-tree`（DNS/网络不可用）；故以 GitHub 服务端的三方合并可合并性计算作为正式只读模拟。服务端没有提供逐文件冲突标注，因此下列逐文件清单由共同祖先、main 六个提交净改动文件及两个分支的最终文件内容交叉核对得出。

### 冲突文件与类型

| 文件 | 类型 | 核对结果 | 建议解决方式 |
|---|---|---|---|
| `backend/app/api/semiconductor_quality.py` | add/add（共同祖先无此路径，两个分支分别新增不同内容） | feature 125,304 bytes；main 59,205 bytes。feature 已有失败封装检验禁止接受/让步接收，并进一步强制缺陷代码及客观证据。 | 保留 feature 完整实现；以回归测试确认 main 的失败处置约束仍成立。 |
| `backend/tests/test_semiconductor_quality_validation.py` | add/add | feature 51,845 bytes；main 12,018 bytes。feature 测试覆盖范围明显更广，含失败封装检验不能 accept/use_as_is、缺陷代码及证据要求。 | 保留 feature 测试集；确认 main 两条核心断言被现有测试覆盖。 |
| `frontend/src/ExternalProvidersWorkspace.tsx` | add/add | feature 14,015 bytes；main 7,984 bytes。feature 额外包含绩效、复发分析、复评预警分页能力。 | 保留 feature 工作区；如 main 有独有表单/日期处理修正，逐项移植而非整文件覆盖。 |
| `backend/migrations/versions/0234_quality_objective_approval_lifecycle.py` | add/add（相同 revision 路径分别新增） | 两边 revision 和 down_revision 相同，但内容不同；feature 还增加 approved_at 不得晚于当前时间的数据库约束。 | 只保留一个 revision 文件，优先保留 feature 版本并确认 main 的触发器约束完整；不可保留两个同 revision 文件。 |

`backend/app/api/external_test_results.py` 不列为 main 最终树冲突：main 在 4f5c55c 添加、在 50a3ebc 删除，净变化为无；feature 文件应保留。

### 整体建议

- 4 个 add/add 冲突均可在获准的集成工作中以 feature 更完整版本为基础处理；当前没有证据要求立即改写 feature 业务代码。
- 这次审查不自动把 main 独有提交 cherry-pick 到 feature，因为同 revision 迁移和同路径文件冲突需要整体集成策略与数据库回归验证。
- 正式集成时应先在独立集成分支处理上述 4 个文件，运行迁移链、后端完整测试、前端测试、容器测试及完整 E2E；本次未做合并或集成修复。

## 3. 最终验收证据与 CI 对应关系

本次重新下载并核验 GitHub Actions run `50719594395` 的 artifact `17403048555`（`phase3-trial-acceptance-evidence`）。该 workflow run 的 head SHA 正是 `f0d20a2f80de0dcb20e9f1694c5f94895c27f7f5`，因此该证据包确实对应审查基线的完整提交及其 CI，而非仅引用较早 run 的 artifact。

本地下载文件：`latest-trial-acceptance-evidence.zip`  
SHA-256：`8eebd1b1d3038af22dbdd2ef15357e2b079ab1c4d529f5847fe854839c530779`

核验包内机器可读证据：
- `summary.json`：13 tests、0 failures、0 errors、0 skipped，result PASS。
- `business-steps.json`：8 个业务阶段全部 PASS。
- `backup-restore-summary.json`：result PASS，132 张数据库表、5 个附件文件已比较。
- `attachments-source.sha256` 与 `attachments-restored.sha256`：5 条 SHA-256 清单一致。
- 所有证据均标记 `SYNTHETIC_TRIAL_ACCEPTANCE_NOT_REAL_LAB_VALIDATION`，不是生产或真实实验室记录。

## 4. 安全边界

- main HEAD 在本次审查前后均为 `2edc1237cd5a78ff61d0373a5a7ba987fa85ce90`；没有 merge、rebase、force-push 或 main 写操作。
- feature 的试用数据仍标注为合成数据并隔离；证据包不应被用作真实实验室验证、人员能力授权、设备校准或 CNAS 认可证明。
- 本审查提交只更新发布准备文档；代码冲突解决和正式合并继续等待所有者明确批准。
