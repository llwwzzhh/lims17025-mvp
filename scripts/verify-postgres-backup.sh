#!/usr/bin/env bash
set -Eeuo pipefail

if [[ $# -ne 1 ]]; then
  echo "用法：$0 <备份文件.dump>" >&2
  exit 2
fi
BACKUP_FILE="$(realpath "$1")"
CHECKSUM_FILE="$BACKUP_FILE.sha256"

if [[ ! -f "$BACKUP_FILE" || ! -s "$BACKUP_FILE" ]]; then
  echo "错误：备份文件不存在或为空：$BACKUP_FILE" >&2
  exit 1
fi
if [[ ! -f "$CHECKSUM_FILE" ]]; then
  echo "错误：缺少 SHA-256 校验文件：$CHECKSUM_FILE" >&2
  exit 1
fi

(
  cd "$(dirname "$BACKUP_FILE")"
  sha256sum --check "$(basename "$CHECKSUM_FILE")"
)
echo "正在检查 PostgreSQL custom-format 归档目录……"
docker compose exec -T db pg_restore --list < "$BACKUP_FILE" > /dev/null
echo "备份结构校验成功。注意：这不等同于实际恢复演练；请在隔离数据库中完成恢复测试。"
