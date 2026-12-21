#!/usr/bin/env bash
set -Eeuo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"
for command in docker date; do command -v "$command" >/dev/null 2>&1 || { echo "缺少命令：$command" >&2; exit 1; }; done
docker compose config --quiet
API_CID="$(docker compose ps -q api | head -n 1)"
WEB_CID="$(docker compose ps -q web | head -n 1)"
[[ -n "$API_CID" && -n "$WEB_CID" ]] || { echo "升级前必须有运行中的 API 和 Web 容器。" >&2; exit 1; }
OLD_API_IMAGE_REF="$(docker inspect "$API_CID" --format '{{.Config.Image}}')"
OLD_WEB_IMAGE_REF="$(docker inspect "$WEB_CID" --format '{{.Config.Image}}')"
OLD_API_IMAGE_ID="$(docker inspect "$API_CID" --format '{{.Image}}')"
OLD_WEB_IMAGE_ID="$(docker inspect "$WEB_CID" --format '{{.Image}}')"
BACKUP_DIR="${BACKUP_DIR:-$ROOT_DIR/backups/upgrade-$(date -u +%Y%m%dT%H%M%SZ)}"
mkdir -p "$BACKUP_DIR"
echo "步骤 1/4：创建升级前数据库与附件一致性备份……"
BACKUP_DIR="$BACKUP_DIR" bash scripts/backup-lims.sh
MANIFESTS=("$BACKUP_DIR"/lims-backup-*.manifest)
[[ ${#MANIFESTS[@]} -eq 1 && -s "${MANIFESTS[0]}" ]] || { echo "未找到唯一的升级前备份清单，停止升级。" >&2; exit 1; }
MANIFEST="${MANIFESTS[0]}"
bash scripts/verify-lims-backup.sh "$MANIFEST"
echo "保存旧版 API/Web 镜像，以便数据库回滚后恢复兼容的应用版本……"
docker save "$OLD_API_IMAGE_REF" -o "$BACKUP_DIR/old-api-image.tar"
docker save "$OLD_WEB_IMAGE_REF" -o "$BACKUP_DIR/old-web-image.tar"
chmod 600 "$BACKUP_DIR/old-api-image.tar" "$BACKUP_DIR/old-web-image.tar"
(cd "$BACKUP_DIR" && sha256sum old-api-image.tar > old-api-image.tar.sha256 && sha256sum old-web-image.tar > old-web-image.tar.sha256)
OLD_API_IMAGE_SHA="$(sha256sum "$BACKUP_DIR/old-api-image.tar" | awk '{print $1}')"
OLD_WEB_IMAGE_SHA="$(sha256sum "$BACKUP_DIR/old-web-image.tar" | awk '{print $1}')"
cat > "$BACKUP_DIR/upgrade-images.manifest" <<EOF
api_image_ref=$OLD_API_IMAGE_REF
api_image_file=old-api-image.tar
api_image_sha256=$OLD_API_IMAGE_SHA
web_image_ref=$OLD_WEB_IMAGE_REF
web_image_file=old-web-image.tar
web_image_sha256=$OLD_WEB_IMAGE_SHA
EOF
chmod 600 "$BACKUP_DIR/upgrade-images.manifest"
rollback() {
  echo "升级失败：开始从升级前备份回滚数据库与附件……" >&2
  set +e
  docker compose stop api web >/dev/null 2>&1
  RESTORE_START_API=0 bash scripts/restore-lims.sh "$MANIFEST"
  local restore_status=$?
  if [[ $restore_status -ne 0 ]]; then
    echo "严重错误：备份恢复失败。API/Web 保持停止；不要继续写入数据库。备份清单：$MANIFEST" >&2
    return 1
  fi
  if ! (cd "$BACKUP_DIR" && sha256sum --check old-api-image.tar.sha256 old-web-image.tar.sha256); then
    echo "严重错误：旧版应用镜像归档校验失败。" >&2
    return 1
  fi
  if ! docker load -i "$BACKUP_DIR/old-api-image.tar" || ! docker load -i "$BACKUP_DIR/old-web-image.tar"; then
    echo "严重错误：旧版应用镜像恢复失败。请保留备份并人工恢复镜像。" >&2
    return 1
  fi
  docker compose up -d --no-build api web
  local start_status=$?
  if [[ $start_status -ne 0 ]]; then
    echo "严重错误：旧版应用容器未能重新启动。备份清单：$MANIFEST" >&2
    return 1
  fi
  echo "数据库、附件和旧版应用镜像已回滚。请检查健康状态及日志；备份保留在：$MANIFEST"
  return 0
}
echo "步骤 2/4：构建新版本应用镜像……"
if ! docker compose build api web; then
  echo "镜像构建失败；数据库未升级，原运行容器保持不变。备份保留在：$MANIFEST" >&2
  exit 1
fi
echo "步骤 3/4：启动新版本并执行数据库迁移……"
if ! docker compose up -d api web; then rollback || true; exit 1; fi
echo "步骤 4/4：等待 API 健康检查……"
HEALTHY=0
for _ in $(seq 1 60); do
  CURRENT_API_CID="$(docker compose ps -q api | head -n 1)"
  if [[ -n "$CURRENT_API_CID" ]]; then
    STATUS="$(docker inspect "$CURRENT_API_CID" --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' 2>/dev/null || true)"
    if [[ "$STATUS" == "healthy" ]]; then HEALTHY=1; break; fi
    if [[ "$STATUS" == "unhealthy" || "$STATUS" == "exited" || "$STATUS" == "dead" ]]; then break; fi
  fi
  sleep 5
done
if [[ "$HEALTHY" -ne 1 ]]; then
  echo "新版本 API 未在限定时间内通过健康检查。" >&2
  rollback || true
  exit 1
fi
echo "升级成功。升级前备份已保留：$MANIFEST"
echo "请继续执行业务冒烟测试，并在确认前不要删除该备份。"
