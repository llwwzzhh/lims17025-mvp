#!/usr/bin/env bash
set -Eeuo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"
if [[ $# -ne 1 ]]; then echo "用法：$0 <lims-backup-*.manifest>" >&2; exit 2; fi
MANIFEST="$(realpath "$1")"
[[ -f "$MANIFEST" ]] || { echo "备份清单不存在。" >&2; exit 1; }
bash scripts/verify-lims-backup.sh "$MANIFEST"
read_value() { awk -F= -v key="$1" '$1 == key {sub(/^[^=]*=/, ""); print; exit}' "$MANIFEST"; }
DB_FILE="$(dirname "$MANIFEST")/$(read_value database_file)"
ATTACH_FILE="$(dirname "$MANIFEST")/$(read_value attachments_file)"
[[ -s "$DB_FILE" && -s "$ATTACH_FILE" ]] || { echo "备份文件缺失或为空。" >&2; exit 1; }
API_CID="$(docker compose ps -aq api | head -n 1)"
[[ -n "$API_CID" ]] || { echo "无法定位 API 容器，拒绝恢复附件卷。" >&2; exit 1; }
ATTACHMENT_VOLUME="$(docker inspect "$API_CID" --format '{{range .Mounts}}{{if eq .Destination "/app/var/lims-attachments"}}{{.Name}}{{end}}{{end}}')"
[[ -n "$ATTACHMENT_VOLUME" ]] || { echo "无法定位附件卷，拒绝恢复。" >&2; exit 1; }
docker compose ps -q db | grep -q . || { echo "数据库容器未运行，无法恢复。" >&2; exit 1; }
echo "停止 API 写入……"
docker compose stop api >/dev/null
echo "重建数据库并恢复 PostgreSQL 归档（移除升级后新增对象）……"
docker compose exec -T db sh -ec '
  dropdb --if-exists --force --username="$POSTGRES_USER" "$POSTGRES_DB"
  createdb --username="$POSTGRES_USER" --owner="$POSTGRES_USER" "$POSTGRES_DB"
  pg_restore --exit-on-error --no-owner --no-acl --username="$POSTGRES_USER" --dbname="$POSTGRES_DB"
' < "$DB_FILE"
echo "恢复附件卷……"
docker run --rm -v "$ATTACHMENT_VOLUME:/data" -v "$ATTACH_FILE:/backup.tar.gz:ro" alpine:3.21 sh -ec 'find /data -mindepth 1 -maxdepth 1 -exec rm -rf -- {} +; tar -xzf /backup.tar.gz -C /data'
echo "数据库与附件已恢复到清单记录的备份时间点。"
if [[ "${RESTORE_START_API:-1}" == "1" ]]; then
  docker compose start api >/dev/null
  echo "API 已重新启动；请检查健康状态及应用日志。"
else
  echo "RESTORE_START_API=0：API 保持停止，等待部署方切回与恢复后数据库兼容的应用镜像。"
fi
