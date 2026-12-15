# PostgreSQL 备份与恢复操作规程

## 适用范围

本规程适用于本项目 Docker Compose 部署中的 PostgreSQL 数据库。数据库备份不包含独立 Docker 卷中的附件文件（`lims_attachments`）；附件卷必须另行做一致性备份，并与数据库备份建立同一备份批次标识。不要把备份唯一副本留在运行数据库的同一主机或同一磁盘。

## 创建数据库备份

1. 确认服务健康，且当前目录为仓库根目录。
2. 确认根目录 `.env` 已设置强唯一的数据库密码；不要把密码写入命令行或提交到 Git。
3. 执行：

```bash
bash scripts/backup-postgres.sh
```

脚本使用 PostgreSQL custom archive 格式导出数据库，设置备份目录权限为仅当前用户可访问，并生成 SHA-256 校验文件。默认输出到 `backups/`；可通过 `BACKUP_DIR=/受控路径 bash scripts/backup-postgres.sh` 指定其他目录。备份目录应加入本机访问控制，并复制到独立存储介质。仓库忽略规则应确保备份不会被提交。

## 校验备份

在运行着同一 Compose 项目数据库服务的环境中执行：

```bash
bash scripts/verify-postgres-backup.sh backups/lims-postgres-<UTC时间>.dump
```

校验包括 SHA-256 一致性和 `pg_restore --list` 对归档目录的解析。此检查不能证明备份可完整恢复，也不能代替恢复演练。

## 完整 LIMS 数据集备份（数据库 + 附件）

PT/ILC 原始证据、受控文件 PDF、报告文件等存放在独立附件卷 `lims_attachments`，只备份 PostgreSQL 会遗漏这些文件。建议使用完整备份脚本，在同一批次内备份数据库和附件卷：

```bash
bash scripts/backup-lims.sh
```

脚本会在备份期间暂停 API 写入，导出 PostgreSQL custom-format 数据库，并归档 API 容器挂载的附件卷；生成包含数据库/附件文件名、SHA-256、UTC 时间和 Git revision 的清单。若 API 备份前正在运行，脚本退出时会尝试恢复其运行状态；若备份前未运行，脚本不会擅自启动它。

校验同一批次：

```bash
bash scripts/verify-lims-backup.sh backups/lims-backup-<UTC时间>.manifest
```

校验包括数据库 SHA-256、PostgreSQL 归档目录、附件 SHA-256 和 tar 目录结构。校验通过仍不等同于实际恢复演练；必须在隔离环境恢复数据库和附件卷，并抽查文件摘要、报告 PDF、原始检测文件及数据库附件引用。

## 恢复前的强制检查

恢复可能覆盖目标数据库中的对象和数据。**不要对生产数据库直接试运行恢复命令。**

- 先将数据库备份、校验文件及附件卷备份复制到隔离环境。
- 核对目标环境、数据库名、数据库用户和备份批次；确认目标不是生产环境。
- 在隔离环境完成 SHA-256 与归档目录校验。
- 先保留目标数据库当前状态的独立备份。
- 恢复时停止 API 写入服务，并由有权限的数据库管理员在已确认的隔离目标数据库中执行恢复。
- 使用 `pg_restore --exit-on-error`；恢复后核对 Alembic 版本、关键表记录数、附件引用和代表性报告/PDF。
- 记录备份时间、SHA-256、目标环境、操作者、恢复结果和验证证据。

本仓库目前提供备份生成和归档校验脚本，**不提供自动覆盖数据库的恢复脚本**。实际恢复演练仍需在部署环境中执行并留存证据。

## 运维注意事项

- 数据库卷 `postgres_data` 与附件卷 `lims_attachments` 是不同数据集，必须分别纳入备份策略。
- 备份文件可能包含个人信息、客户资料和检测数据，应加密传输、限制访问并设置保留期限。
- 定期执行隔离恢复演练；仅有备份文件或校验通过不代表具备可恢复性。
- 应在每次重要迁移前备份，并在升级后验证应用和数据。
