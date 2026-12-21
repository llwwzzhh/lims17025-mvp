#!/usr/bin/env bash
set -Eeuo pipefail

if [[ $# -ne 1 ]]; then
  echo "用法：$0 <lims-backup-*.manifest>" >&2
  exit 2
fi
MANIFEST="$(realpath "$1")"
[[ -f "$MANIFEST" ]] || { echo "清单文件不存在。" >&2; exit 1; }
BACKUP_DIR="$(dirname "$MANIFEST")"

read_value() {
  awk -F= -v key="$1" '$1 == key {sub(/^[^=]*=/, ""); print; exit}' "$MANIFEST"
}
FORMAT="$(read_value format)"
DB_NAME="$(read_value database_file)"
DB_SHA="$(read_value database_sha256)"
ATTACH_NAME="$(read_value attachments_file)"
ATTACH_SHA="$(read_value attachments_sha256)"

[[ "$FORMAT" == "lims-backup-v1" ]] || { echo "不支持的备份清单格式。" >&2; exit 1; }
[[ "$DB_NAME" =~ ^lims-database-[0-9]{8}T[0-9]{6}Z\.dump$ ]] || { echo "数据库备份文件名无效。" >&2; exit 1; }
[[ "$ATTACH_NAME" =~ ^lims-attachments-[0-9]{8}T[0-9]{6}Z\.tar\.gz$ ]] || { echo "附件备份文件名无效。" >&2; exit 1; }
[[ "$DB_SHA" =~ ^[a-fA-F0-9]{64}$ && "$ATTACH_SHA" =~ ^[a-fA-F0-9]{64}$ ]] || { echo "SHA-256 清单值无效。" >&2; exit 1; }

DB_FILE="$BACKUP_DIR/$DB_NAME"
ATTACH_FILE="$BACKUP_DIR/$ATTACH_NAME"
[[ -s "$DB_FILE" && -s "$ATTACH_FILE" ]] || { echo "数据库或附件备份缺失/为空。" >&2; exit 1; }

ACTUAL_DB_SHA="$(sha256sum "$DB_FILE" | awk '{print $1}')"
ACTUAL_ATTACH_SHA="$(sha256sum "$ATTACH_FILE" | awk '{print $1}')"
[[ "$ACTUAL_DB_SHA" == "$DB_SHA" ]] || { echo "数据库 SHA-256 不匹配。" >&2; exit 1; }
[[ "$ACTUAL_ATTACH_SHA" == "$ATTACH_SHA" ]] || { echo "附件 SHA-256 不匹配。" >&2; exit 1; }

echo "校验 PostgreSQL custom archive……"
docker run --rm -i postgres:16-alpine pg_restore --list < "$DB_FILE" >/dev/null
echo "校验附件 tar.gz 目录与路径安全……"
ATTACH_ENTRIES="$(docker run --rm -i alpine:3.21 tar -tzf - < "$ATTACH_FILE")"
while IFS= read -r entry; do
  entry="\${entry#./}"
  [[ -n "$entry" || "$entry" == "." ]] && {
    case "$entry" in
      /*|..|../*|*/../*|*/..)
        echo "附件归档包含不安全路径，拒绝恢复：$entry" >&2
        exit 1
        ;;
    esac
  }
done <<< "$ATTACH_ENTRIES"
echo "完整 LIMS 备份的 SHA-256、数据库归档目录和附件路径安全校验均通过。"
echo "注意：结构校验不等同于隔离环境实际恢复演练。"
