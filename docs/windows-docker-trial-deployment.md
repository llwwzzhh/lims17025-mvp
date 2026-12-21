# Windows Docker Desktop 试用部署与验收

## 适用范围与安全边界

本指南用于在实验室隔离的 Windows 11 电脑上启动独立 LIMS 试用实例。建议先使用专用测试电脑或虚拟机；不要把真实客户资料、真实样品记录、正式检测结果或受控报告放入演示实例。默认端口仅绑定本机回环地址，演示数据库与正式数据库必须分离。试用环境不是生产部署，也不代表系统已完成 ISO/IEC 17025 预期用途确认。

## 一键启动

1. 安装并启动 Docker Desktop，确认 Docker Engine 状态为 Running。
2. 下载/检出本仓库的 `feature/enterprise-lims-iso17025` 分支，进入仓库根目录。
3. 以普通用户打开 PowerShell，运行：

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\Start-LimsTrial.ps1
```

脚本首次运行时生成本机 `.env` 与随机数据库/JWT 密钥，不覆盖已有配置；然后构建并启动 PostgreSQL、API、Web，轮询 API readiness 和 Web 健康端点。若启动失败，运行 `docker compose logs --tail=200 api web db` 检查原因。

## 首次管理员初始化

服务就绪后，在仓库根目录执行：

```powershell
docker compose exec api python -m app.bootstrap_admin
```

按交互提示创建首位管理员，密码至少 12 位。初始化命令要求数据库已升级到当前 Alembic head，并拒绝重复用户名；密码只输入交互提示，不写入脚本、命令历史或仓库。创建后登录 `http://localhost:5173`。请立即用管理员账号验证登录，并按岗位建立独立账号和最小权限；不要多人共用管理员账号。

## 演示数据（必须单独、显式执行）

演示数据不会随启动脚本自动生成。只有在确认当前连接的是试用实例后，才运行：

```powershell
.\scripts\New-LimsDemoData.ps1
```

脚本交互读取管理员凭据，调用正式 API 建立带 `DEMO-` 编号、演示标识及 `.invalid` 邮箱的客户、合同和收样记录。它不会生成真实检测结论、真实设备校准、真实人员能力、真实签字或真实报告。演示样例不得复制到正式数据库、不得用作 CNAS/ISO 证据、不得冒充客户交付记录。

主数据迁移模板是另一项独立工具；正式台账导入前必须在隔离环境预检并由数据责任人复核，不得把演示工作表导入正式库。

## 可重复的端到端验收

完整 API 流程由 PostgreSQL E2E 测试驱动，覆盖合同评审、收样、受控方法与产品规格、设备与校准、人员能力授权、CSV/XLS/XLSX 导入与原始文件追溯、检测记录、失败结果关联 NC、FA/CAPA、复测、报告审核批准交付、修订/替代交付、投诉/召回、权限与审计。CI 在独立 PostgreSQL 服务中执行该测试并归档 JUnit 证据。

在本机运行验收脚本前，必须先创建专用空测试数据库（名称中包含 trial、e2e 或 test），并将 `DATABASE_URL` 指向 loopback PostgreSQL；脚本不会创建或删除数据库：

```bash
export DATABASE_URL='postgresql+asyncpg://lims:密码@127.0.0.1:5432/lims_trial'
export JWT_SECRET='本机试用密钥'
export LIMS_TRIAL_ACCEPTANCE_ALLOW_DB_WRITE=1
bash scripts/run-trial-acceptance.sh
```

脚本拒绝远程数据库和名称不明确的数据库，升级 schema 后运行完整 E2E，并输出 `artifacts/trial-acceptance/junit.xml` 与 `summary.json`。PASS 仅表示合成数据下自动化软件流程通过，不代表现场设备、打印机、真实方法、真实人员能力或实验室质量体系已通过验证。

## 停止服务

```powershell
docker compose down
```

此命令保留数据库和附件命名卷。**不要使用 `docker compose down -v`**，除非已确认该试用实例所有数据均可永久销毁且不需留存。

## 故障排查

- 服务状态：`docker compose ps`
- 日志：`docker compose logs --tail=200 db api web`
- readiness：浏览器访问 `http://localhost:8000/health/ready`
- 端口冲突：修改本机 `.env` 的 `POSTGRES_PORT`、`API_PORT`、`WEB_PORT`，再重启服务。
- 管理员初始化失败：确认迁移已完成（API healthy），再运行 bootstrap 命令；不要通过直接 SQL 插入用户绕过密码哈希和初始化保护。
