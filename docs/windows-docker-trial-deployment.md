# Windows Docker Desktop 试用部署与验收

## 适用范围与安全边界

本指南用于在实验室隔离的 Windows 11 电脑上启动独立 LIMS 试用实例。建议使用专用测试电脑或虚拟机；不要把真实客户资料、真实样品记录、正式检测结果或受控报告放入演示实例。默认端口仅绑定本机回环地址。普通试用与演示实例使用不同的 Compose project、数据库名、端口和命名卷；演示数据不得进入正式数据库。试用环境不是生产部署，也不代表系统已完成 ISO/IEC 17025 预期用途确认。

## 普通试用环境启动

1. 安装并启动 Docker Desktop，确认 Docker Engine 状态为 Running。
2. 检出仓库的 `feature/enterprise-lims-iso17025` 分支，进入仓库根目录。
3. 以普通用户打开 PowerShell，运行：

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\start-lims-windows.ps1
```

脚本首次运行时生成本机 `.env` 与随机数据库/JWT 密钥，不覆盖已有配置；使用独立的 `lims-trial` Compose project 构建并启动 PostgreSQL、API、Web，轮询 API readiness 和 Web 健康端点。若启动失败，按脚本输出检查容器日志。试用实例默认使用本机端口 5432、8000、5173。

## 首次管理员初始化

普通试用实例服务就绪后，在仓库根目录执行一体化初始化向导：

```powershell
.\\scripts\\initialize-lims-trial.ps1
```

向导核验试用数据库和演示模式、检查 API readiness，然后交互创建首位管理员（密码隐藏输入，至少 12 位，无默认账号或弱口令）。创建完成后，向导在 API 容器内生成并复制四份 Excel 主数据模板到 `templates/master-data`：客户、设备、人员和检测模板。它不会自动导入任何主数据。首次管理员创建只执行一次；需要重新生成模板时使用 `-SkipAdminCreation`，前提是已有管理员。创建后登录 `http://localhost:5173`，按岗位建立独立账号和最小权限；不要多人共用管理员账号。

## 完全隔离的演示实例

演示实例必须通过独立启动器创建，不能复用普通试用实例的 `.env` 或数据库：

```powershell
.\scripts\start-lims-windows.ps1 -Demo
```

此模式使用 `.env.demo`、Compose project `lims-demo`、数据库 `lims_demo`、独立命名卷和非默认端口（Web 55173、API 58000、PostgreSQL 55432）。随后创建演示管理员：

```powershell
docker compose --project-name lims-demo --env-file .env.demo exec api python -m app.bootstrap_admin
```

演示主数据为显式操作；脚本会要求输入确认词 `DEMO`：

```powershell
.\scripts\load-demo-data.ps1
```

后端种子程序再次核验 `LIMS_DEMO_MODE=1` 且数据库名必须为 `lims_demo`，否则拒绝写入。演示数据仅包含带“演示”标记的虚构客户、待评审合同、停用且无真实限值的检测模板；不会创建样品、测量结果、报告、校准或方法验证证据。演示数据不得复制到正式库、不得用作 CNAS/ISO 证据、不得冒充客户交付记录。

## 可重复的端到端验收

完整 API 流程由 PostgreSQL E2E 测试驱动，覆盖合同评审、收样、受控方法与产品规格、设备与校准、人员能力授权、CSV/XLS/XLSX 导入与原始文件追溯、检测记录、失败结果关联 NC、FA/CAPA、复测、报告审核批准交付、修订/替代交付、投诉/召回、权限与审计，以及不合格校准的影响候选识别、影响评估和第三人独立审核。CI 在专用 PostgreSQL 测试数据库中执行该流程，并归档 JUnit、逐阶段 PASS/FAIL JSON，以及对完整验收数据库和附件目录进行备份、隔离恢复、逐表行数比较和逐文件 SHA-256 核对的证据。

在本机运行验收脚本前，必须先创建专用空测试数据库（名称中包含 trial、e2e 或 test），并将 `DATABASE_URL` 指向 loopback PostgreSQL；脚本不会创建或删除数据库：

```bash
export DATABASE_URL='postgresql+asyncpg://lims:密码@127.0.0.1:5432/lims_trial_acceptance'
export JWT_SECRET='本机试用密钥'
export LIMS_TRIAL_ACCEPTANCE_ALLOW_DB_WRITE=1
bash scripts/run-trial-acceptance.sh
```

脚本拒绝远程数据库和名称不明确的数据库，升级 schema 后运行完整 E2E，并输出 `artifacts/trial-acceptance/junit.xml` 与 `summary.json`。PASS 仅表示合成数据下自动化软件流程通过，不代表现场设备、打印机、真实方法、真实人员能力或实验室质量体系已通过验证。

## 停止服务

普通试用实例：

```powershell
docker compose --project-name lims-trial --env-file .env down
```

演示实例：

```powershell
docker compose --project-name lims-demo --env-file .env.demo down
```

以上命令保留数据库和附件命名卷。**不要使用 `down -v`**，除非已确认该实例所有数据均可永久销毁且不需留存。

## 故障排查

- 容器状态：`docker compose --project-name lims-trial --env-file .env ps`
- 日志：`docker compose --project-name lims-trial --env-file .env logs --tail=200 db api web`
- readiness：普通试用访问 `http://localhost:8000/health/ready`；演示实例访问 `http://localhost:58000/health/ready`。
- 端口冲突：仅修改对应实例自己的 env 文件，确认端口与其他服务不冲突后重启。
- 管理员初始化失败：确认迁移已完成，再运行 bootstrap 命令；不要通过直接 SQL 插入用户绕过密码哈希和初始化保护。
