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

## 2. 正式只读合并冲突模拟（合并前记录）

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


## 5. 2026-12-21 已批准合并与最终验证

- 用户已明确批准将 `feature/enterprise-lims-iso17025` 合并到 `main`，并指定四个 add/add 冲突保留 feature 版本。
- 合并前再次核对 refs：main `2edc1237cd5a78ff61d0373a5a7ba987fa85ce90`；feature `e095672815f9fa5164934c4d1739b40bec10eddf`；merge base `7cc71524f894cf49c010bb8f48f0ce830409f6ea`；main 独有提交仍为本文第 1 节所列六项，净改动仅涉及四个冲突路径。未发现审查结论变化或其他未审查文件改动。
- 通过 GitHub Git database 创建双父 merge commit `3a9fead26fa7f74e4db179de61987c32ab203123`，父节点依次为原 main 与 feature HEAD，tree SHA `897e6ae0fdfe82bfcc37813934aeefa3730b9b63`（等于 feature HEAD tree）。随后以 expected_sha 保护、force=false 更新 main；没有 force push、rebase、squash 或历史改写。
- 四个冲突解决：`backend/app/api/semiconductor_quality.py`、`backend/tests/test_semiconductor_quality_validation.py`、`frontend/src/ExternalProvidersWorkspace.tsx`、`backend/migrations/versions/0234_quality_objective_approval_lifecycle.py` 均保留 feature 版本。main 的失败封装检验拒绝接收意图由 feature 更强的失败处置/缺陷代码/证据约束及回归测试覆盖；外部服务商工作区保留绩效、复发分析、分页预警；质量目标迁移保留同 revision 唯一迁移和更强约束。main 独有提交 4f5c55c 与 50a3ebc 对 external_test_results.py 的添加/撤销成对，最终 main 树净变化为无；feature 文件保留。
- 为确保 main push 会运行完整 CI，更新 `.github/workflows/ci.yml`：push 分支由仅 `feature/**` 扩展为 `feature/**` 和 `main`。该工作流修正提交 `0aa9feb66ccf09277de159ffe7e0aa430e43ec04` 触发完整 main CI run `50722192056`。
- CI run `50722192056` 对 main SHA `0aa9feb66ccf09277de159ffe7e0aa430e43ec04`：Backend success、Frontend success、Containers success。Backend job 实际执行完整单测、trial acceptance、基线升级保留验证、migration downgrade/re-upgrade 与性能基准；Containers job实际执行 compose 构建、Windows 试用初始化、备份与 Nginx 验证。
- 验收 artifact `17405460800`（`phase3-trial-acceptance-evidence`）已下载检查：13/13 tests PASS，0 failures/errors/skipped；8/8 业务阶段 PASS；数据库 132 张表、附件 5 个文件逐项 SHA-256 比较通过；源与恢复附件哈希清单一致。证据类型仍为 `SYNTHETIC_TRIAL_ACCEPTANCE_NOT_REAL_LAB_VALIDATION`。
- 验收证据 ZIP SHA-256：`dd1b872505f6aa971e2d4b57d3e2b846453120dbc3d81a0d6ca0b00d81bef419`。
- （历史状态，已由 v1.0.0 定版提交覆盖）合并审查时尚未统一软件版本号或建立正式变更日志；现已由定版提交 `2d16c936d0efb3df99d54c9153a6ff157d40f0b4` 统一为 `1.0.0`，并补齐 `VERSION`、前后端版本元数据、容器标签、正式变更日志及发布说明。
- 合成试用数据与真实实验室记录继续严格区分；本次通过不等于真实现场验收、方法确认或 CNAS 认可。
