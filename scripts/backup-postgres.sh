#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if ! command -v docker >/dev/null 2>&1; then
  echo "错误：未找到 docker 命令。" >&2
  exit 1
fi
if ! docker compose config --quiet; then
  echo "错误：Docker Compose 配置无效；请先检查 .env。" >&2
  exit 1
fi

BACKUP_DIR="${BACKUP_DIR:-$ROOT_DIR/backups}"
mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"
umask 077

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
BACKUP_FILE="$BACKUP_DIR/lims-postgres-$STAMP.dump"
if [[ -e "$BACKUP_FILE" || -e "$BACKUP_FILE.sha256" ]]; then
  echo "错误：备份目标已存在：$BACKUP_FILE" >&2
  exit 1
fi

echo "正在从 Compose 数据库容器导出 PostgreSQL custom-format 备份……"
if ! docker compose exec -T db sh -ec 'pg_dump --format=custom --no-owner --no-acl --username="$POSTGRES_USER" "$POSTGRES_DB"' > "$BACKUP_FILE"; then
  rm -f "$BACKUP_FILE"
  echo "错误：数据库导出失败，已删除不完整文件。" >&2
  exit 1
fi
if [[ ! -s "$BACKUP_FILE" ]]; then
  rm -f "$BACKUP_FILE"
  echo "错误：备份文件为空。" >&2
  exit 1
fi

(
  cd "$BACKUP_DIR"
  sha256sum "$(basename "$BACKUP_FILE")" > "$(basename "$BACKUP_FILE").sha256"
)
chmod 600 "$BACKUP_FILE" "$BACKUP_FILE.sha256"
echo "备份完成：$BACKUP_FILE"
echo "校验文件：$BACKUP_FILE.sha256"
echo "提示：请将备份和校验文件复制到独立、受访问控制的存储位置。"
