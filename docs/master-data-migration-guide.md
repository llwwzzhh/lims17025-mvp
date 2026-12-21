# 主数据迁移工具使用指南

## 支持范围

本工具用于把既有台账迁入独立实验室 LIMS，支持四类主数据：

| 类型 | 导入类型 | 唯一编号 | 处理策略 |
|---|---|---|---|
| 客户 | `customers` | `customer_code` | 新建，不覆盖 |
| 设备 | `equipment` | `equipment_code` | 新建设备台账；不导入校准证书或校准结论 |
| 人员 | `personnel` | `username` | 新建为停用账号；不导入密码和角色 |
| 检测项目/模板 | `test_templates` | `template_code` | 新建为停用模板；不自动启用或批准限值 |

支持 Excel `.xlsx`、旧版 Excel `.xls` 和 CSV（UTF-8/UTF-8 BOM）。列名必须与模板中的英文键一致。日期时间使用 ISO 格式；JSON 字段必须是 JSON 对象。

## 生成 Excel 模板

在仓库根目录运行：

```bash
python scripts/generate-master-data-templates.py --output-dir templates/master-data
```

生成四个工作簿：`customers-master-data-template.xlsx`、`equipment-master-data-template.xlsx`、`personnel-master-data-template.xlsx`、`test_templates-master-data-template.xlsx`。每个工作簿有“导入数据”“填写说明”和“演示样例（非真实）”工作表。导入器只读取“导入数据”工作表；演示样例不会被导入。

CI 同时生成并上传 `master-data-migration-templates` artifact，供下载使用。

## 先预检，再显式导入

默认是只读预检，不写数据库。以客户台账为例：

```bash
docker compose cp ./customers.xlsx api:/tmp/customers.xlsx
docker compose exec -T api python -m app.master_data_import --type customers --file /tmp/customers.xlsx --report /tmp/customers-errors.csv
docker compose cp api:/tmp/customers-errors.csv ./customers-errors.csv
```

修正错误报告中所有行后重新预检。确认无错误且经实验室数据责任人复核后，才显式执行写入：

```bash
docker compose exec -T api python -m app.master_data_import --type customers --file /tmp/customers.xlsx --report /tmp/customers-errors.csv --apply --actor-username <已启用系统管理员用户名>
```

对设备、人员和检测模板分别使用 `--type equipment`、`--type personnel` 和 `--type test_templates`。不要把尖括号占位符原样输入命令。

## 校验、错误报告和追溯

- 检查必填字段、长度、邮箱、日期时间、JSON 对象、文件内重复编号和数据库中已存在的编号。
- 发现任何错误时整个文件不写入；不会部分导入，也不会覆盖现有记录。
- 错误报告为 UTF-8 BOM CSV，含行号、字段、错误代码和中文说明。
- 显式导入时原始文件会以只读审计副本形式归档到附件存储的 `master-data-imports` 目录，并记录 SHA-256、原始文件名、来源行号和执行管理员审计事件。
- 该工具不导入客户合同审批结果、校准证书、人员能力证明、方法批准或真实测量结果。

## 安全默认值

- 人员导入账号默认停用、随机未知密码、无角色；管理员必须另行设置密码、分配最小权限，并由实验室独立完成能力评价和授权。导入不等于岗位授权。
- 检测模板默认停用，验收准则不得从演示样例推定；须按产品规格、受控方法、决策规则和独立审核程序配置。
- 设备导入只建立资产主数据，并将设备设为“停用/待核验”状态；完成校准证书、校准结果、期间核查和维护资料核验后，须按设备恢复使用流程另行批准。
- 演示样例全部带 DEMO 编号及“演示”文字；不得导入正式库或作为真实台账证据。
- 首次迁移前先备份数据库，并在试用环境预检。正式导入前由数据责任人确认字段映射、唯一编号规则和记录保留要求。
