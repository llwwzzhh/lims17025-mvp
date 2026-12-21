#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

for command in docker sha256sum awk date flock; do
  command -v "$command" >/dev/null 2>&1 || { echo "缺少命令：$command" >&2; exit 1; }
done
docker compose config --quiet

BACKUP_DIR="${BACKUP_DIR:-$ROOT_DIR/backups}"
mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"
umask 077

# Serialize scheduled and manually-triggered backups. Without this lock, two
# runs started in the same UTC second could both pass the filename check and
# truncate/write the same database, attachment, or manifest files.
exec 9>"$BACKUP_DIR/.lims-backup.lock"
chmod 600 "$BACKUP_DIR/.lims-backup.lock"
if ! flock -n 9; then
  echo "已有 LIMS 备份任务正在运行；本次任务安全退出。" >&2
  exit 1
fi

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
DB_FILE="$BACKUP_DIR/lims-database-$STAMP.dump"
ATTACH_FILE="$BACKUP_DIR/lims-attachments-$STAMP.tar.gz"
MANIFEST="$BACKUP_DIR/lims-backup-$STAMP.manifest"
if [[ -e "$DB_FILE" || -e "$ATTACH_FILE" || -e "$MANIFEST" ]]; then
  echo "错误：备份目标已存在，拒绝覆盖：$STAMP" >&2
  exit 1
fi
API_WAS_RUNNING=0
BACKUP_COMPLETE=0
if [[ -n "$(docker compose ps --status running -q api 2>/dev/null || true)" ]]; then
  API_WAS_RUNNING=1
fi

cleanup() {
  local status=$?
  trap - EXIT
  if [[ $API_WAS_RUNNING -eq 1 ]] && ! docker compose start api >/dev/null 2>&1; then
    echo "错误：备份结束后 API 未能自动启动，请立即检查部署状态。" >&2
    status=1
  fi
  if [[ $status -ne 0 && $BACKUP_COMPLETE -eq 0 ]]; then
    rm -f "$DB_FILE" "$ATTACH_FILE" "$MANIFEST"
  fi
  exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

docker compose ps -q db | grep -q . || { echo "数据库容器未运行，请先启动 Compose 数据库。" >&2; exit 1; }
API_CID="$(docker compose ps -aq api | head -n 1)"
if [[ -z "$API_CID" ]]; then
  docker compose create api >/dev/null
  API_CID="$(docker compose ps -aq api | head -n 1)"
fi
[[ -n "$API_CID" ]] || { echo "无法定位 API 容器以确定附件卷。" >&2; exit 1; }
ATTACHMENT_VOLUME="$(docker inspect "$API_CID" --format '{{range .Mounts}}{{if eq .Destination "/app/var/lims-attachments"}}{{.Name}}{{end}}{{end}}')"
[[ -n "$ATTACHMENT_VOLUME" ]] || { echo "无法定位 lims_attachments Docker 卷。" >&2; exit 1; }

echo "暂停 API 写入，创建同一批次的数据库与附件快照……"
if [[ $API_WAS_RUNNING -eq 1 ]]; then
  docker compose stop api >/dev/null
fi

if ! docker compose exec -T db sh -ec 'pg_dump --format=custom --no-owner --no-acl --username="$POSTGRES_USER" "$POSTGRES_DB"' > "$DB_FILE"; then
  echo "数据库导出失败。" >&2
  exit 1
fi
[[ -s "$DB_FILE" ]] || { echo "数据库备份为空。" >&2; exit 1; }

if ! docker run --rm -v "$ATTACHMENT_VOLUME:/data:ro" alpine:3.21 tar -czf - -C /data . > "$ATTACH_FILE"; then
  echo "附件卷归档失败。" >&2
  exit 1
fi
[[ -s "$ATTACH_FILE" ]] || { echo "附件备份为空。" >&2; exit 1; }

DB_NAME="$(basename "$DB_FILE")"
ATTACH_NAME="$(basename "$ATTACH_FILE")"
DB_SHA="$(sha256sum "$DB_FILE" | awk '{print $1}')"
ATTACH_SHA="$(sha256sum "$ATTACH_FILE" | awk '{print $1}')"
GIT_REVISION="$(git rev-parse HEAD 2>/dev/null || printf 'unknown')"
cat > "$MANIFEST" <<EOF
format=lims-backup-v1
created_at_utc=$STAMP
git_revision=$GIT_REVISION
database_file=$DB_NAME
database_sha256=$DB_SHA
attachments_file=$ATTACH_NAME
attachments_sha256=$ATTACH_SHA
EOF
chmod 600 "$DB_FILE" "$ATTACH_FILE" "$MANIFEST"
BACKUP_COMPLETE=1

echo "完整 LIMS 备份完成："
echo "数据库：$DB_FILE"
echo "附件：$ATTACH_FILE"
echo "清单：$MANIFEST"
echo "API 将在脚本退出时恢复到备份前的运行状态。"
