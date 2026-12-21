#!/usr/bin/env bash
set -Eeuo pipefail

[[ -v DATABASE_URL && -n "$DATABASE_URL" ]] || { echo "Set DATABASE_URL to the disposable trial acceptance PostgreSQL database." >&2; exit 2; }
[[ -v LIMS_TRIAL_ACCEPTANCE_ALLOW_DB_WRITE && "$LIMS_TRIAL_ACCEPTANCE_ALLOW_DB_WRITE" == "1" ]] || { echo "Refusing backup/restore without explicit disposable-database opt-in." >&2; exit 2; }

DB_CONFIG="$(mktemp)"
trap 'rm -f "$DB_CONFIG"' EXIT
python - <<'PY' > "$DB_CONFIG"
import base64, os
from sqlalchemy.engine import make_url
url = make_url(os.environ["DATABASE_URL"])
if url.host not in {"localhost", "127.0.0.1", "::1"}:
    raise SystemExit("Refusing backup/restore: database must be loopback.")
if not url.database or not any(token in url.database.lower() for token in ("trial", "e2e", "test")):
    raise SystemExit("Refusing backup/restore: database name must contain trial, e2e or test.")
for value in (url.host, str(url.port or 5432), url.username or "", url.password or "", url.database):
    print(base64.b64encode(value.encode()).decode())
PY
DB_HOST="$(sed -n '1p' "$DB_CONFIG" | base64 -d)"
DB_PORT="$(sed -n '2p' "$DB_CONFIG" | base64 -d)"
DB_USER="$(sed -n '3p' "$DB_CONFIG" | base64 -d)"
DB_PASSWORD="$(sed -n '4p' "$DB_CONFIG" | base64 -d)"
DB_NAME="$(sed -n '5p' "$DB_CONFIG" | base64 -d)"
if [[ ! -v PGPASSWORD || -z "$PGPASSWORD" ]]; then export PGPASSWORD="$DB_PASSWORD"; fi
RESTORE_DB="$DB_NAME"_restore
ARTIFACT_DIR="artifacts/trial-acceptance"
if [[ -v LIMS_TRIAL_ACCEPTANCE_ARTIFACT_DIR ]]; then ARTIFACT_DIR="$LIMS_TRIAL_ACCEPTANCE_ARTIFACT_DIR"; fi
ATTACH_ROOT="backend/var/lims-attachments"
if [[ -v LIMS_ATTACHMENT_STORAGE_ROOT ]]; then ATTACH_ROOT="$LIMS_ATTACHMENT_STORAGE_ROOT"; fi
DUMP_FILE="$ARTIFACT_DIR/full-trial-database.dump"
ATTACHMENT_ARCHIVE="$ARTIFACT_DIR/full-trial-attachments.tar.gz"
RESTORE_DIR="$ARTIFACT_DIR/attachments-restored"
SUMMARY_FILE="$ARTIFACT_DIR/backup-restore-summary.json"
STEPS_FILE="$ARTIFACT_DIR/business-steps.json"
if [[ -v LIMS_TRIAL_ACCEPTANCE_STEPS_PATH ]]; then STEPS_FILE="$LIMS_TRIAL_ACCEPTANCE_STEPS_PATH"; fi
RESTORE_CREATED=0
CURRENT_STEP="initialize"
mkdir -p "$ARTIFACT_DIR"

record_step() {
  local status="$1" message="$2"
  python - "$STEPS_FILE" "$status" "$message" <<'PY'
import json, sys
from pathlib import Path
path, status, message = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {
    "evidence_type": "SYNTHETIC_TRIAL_ACCEPTANCE_NOT_REAL_LAB_VALIDATION",
    "overall_status": "RUNNING",
    "steps": [],
}
data["steps"].append({
    "step": "数据库与附件完整备份/恢复",
    "status": status,
    "assertions": [
        "在独立恢复数据库中恢复完整 PostgreSQL 归档并逐表比较行数",
        "恢复附件归档并逐文件比较 SHA-256",
        message,
    ],
})
if status == "FAIL":
    data["overall_status"] = "FAIL"
elif all(item["status"] == "PASS" for item in data["steps"]):
    data["overall_status"] = "PASS"
else:
    data["overall_status"] = "RUNNING"
path.parent.mkdir(parents=True, exist_ok=True)
path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
PY
}

cleanup() {
  if [[ "$RESTORE_CREATED" == "1" ]]; then
    dropdb --if-exists -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" "$RESTORE_DB" >/dev/null 2>&1 || true
  fi
  rm -f "$DB_CONFIG"
}
trap cleanup EXIT

on_error() {
  local code=$?
  record_step "FAIL" "失败步骤：$CURRENT_STEP；退出码：$code"
  python - "$SUMMARY_FILE" "$CURRENT_STEP" "$code" <<'PY'
import json, sys
from datetime import datetime, timezone
from pathlib import Path
Path(sys.argv[1]).write_text(json.dumps({
    "evidence_type": "SYNTHETIC_TRIAL_ACCEPTANCE_NOT_REAL_LAB_VALIDATION",
    "result": "FAIL",
    "failed_step": sys.argv[2],
    "exit_code": int(sys.argv[3]),
    "generated_at_utc": datetime.now(timezone.utc).isoformat(),
}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
PY
  exit "$code"
}
trap on_error ERR

CURRENT_STEP="检查附件目录和恢复数据库名称"
[[ -d "$ATTACH_ROOT" ]] || { echo "Attachment directory not found: $ATTACH_ROOT" >&2; false; }
if psql -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d postgres -Atc "SELECT 1 FROM pg_database WHERE datname = '$RESTORE_DB'" | grep -q 1; then
  echo "Refusing to overwrite existing restore database '$RESTORE_DB'." >&2
  false
fi

CURRENT_STEP="备份完整业务验收数据库"
pg_dump -Fc --no-owner --no-acl -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$DB_NAME" -f "$DUMP_FILE"
test -s "$DUMP_FILE"

CURRENT_STEP="备份完整附件目录"
tar -czf "$ATTACHMENT_ARCHIVE" -C "$ATTACH_ROOT" .
test -s "$ATTACHMENT_ARCHIVE"
SOURCE_FILE_COUNT="$(find "$ATTACH_ROOT" -type f | wc -l | tr -d ' ')"
[[ "$SOURCE_FILE_COUNT" -gt 0 ]]

CURRENT_STEP="恢复数据库到隔离的新数据库"
createdb -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" "$RESTORE_DB"
RESTORE_CREATED=1
RESTORE_SQL="$ARTIFACT_DIR/full-trial-database.sql"
pg_restore --no-owner --no-acl --file "$RESTORE_SQL" "$DUMP_FILE"
# Newer pg_dump clients may emit a PostgreSQL 17-only session setting.
# Remove only that unsupported SET command before applying the unchanged DDL/data.
sed -i '/transaction_timeout/d' "$RESTORE_SQL"
psql -v ON_ERROR_STOP=1 -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$RESTORE_DB" -f "$RESTORE_SQL"

CURRENT_STEP="逐表核对恢复前后数据库记录数量"
TABLE_COUNT=0
while IFS= read -r table; do
  [[ -n "$table" ]] || continue
  source_count="$(psql -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$DB_NAME" -Atc "SELECT count(*) FROM public.\"$table\"")"
  restored_count="$(psql -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$RESTORE_DB" -Atc "SELECT count(*) FROM public.\"$table\"")"
  [[ "$source_count" == "$restored_count" ]] || {
    echo "Row-count mismatch in table '$table': source=$source_count restored=$restored_count" >&2
    false
  }
  TABLE_COUNT=$((TABLE_COUNT + 1))
done < <(psql -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$DB_NAME" -Atc "SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename")
[[ "$TABLE_COUNT" -gt 0 ]]

CURRENT_STEP="恢复附件并逐文件 SHA-256 核对"
rm -rf "$RESTORE_DIR"
mkdir -p "$RESTORE_DIR"
tar -xzf "$ATTACHMENT_ARCHIVE" -C "$RESTORE_DIR"
RESTORED_FILE_COUNT="$(find "$RESTORE_DIR" -type f | wc -l | tr -d ' ')"
[[ "$SOURCE_FILE_COUNT" == "$RESTORED_FILE_COUNT" ]]
(
  cd "$ATTACH_ROOT"
  find . -type f -print0 | sort -z | xargs -0 -r sha256sum
) > "$ARTIFACT_DIR/attachments-source.sha256"
(
  cd "$RESTORE_DIR"
  find . -type f -print0 | sort -z | xargs -0 -r sha256sum
) > "$ARTIFACT_DIR/attachments-restored.sha256"
diff -u "$ARTIFACT_DIR/attachments-source.sha256" "$ARTIFACT_DIR/attachments-restored.sha256"

CURRENT_STEP="生成机器可读备份恢复证据"
python - "$SUMMARY_FILE" "$DUMP_FILE" "$ATTACHMENT_ARCHIVE" "$TABLE_COUNT" "$SOURCE_FILE_COUNT" "$DB_NAME" "$RESTORE_DB" <<'PY'
import hashlib, json, sys
from datetime import datetime, timezone
from pathlib import Path
summary, dump, attachments, tables, files, source_db, restore_db = sys.argv[1:]
def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()
Path(summary).write_text(json.dumps({
    "evidence_type": "SYNTHETIC_TRIAL_ACCEPTANCE_NOT_REAL_LAB_VALIDATION",
    "result": "PASS",
    "source_database": source_db,
    "restored_database": restore_db,
    "database_tables_compared": int(tables),
    "attachment_files_compared": int(files),
    "database_dump_sha256": digest(dump),
    "attachment_archive_sha256": digest(attachments),
    "generated_at_utc": datetime.now(timezone.utc).isoformat(),
}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
PY
record_step "PASS" "数据库 $TABLE_COUNT 张表、附件 $SOURCE_FILE_COUNT 个文件恢复核对通过。"
echo "PASS: full trial business database and attachment backup/restore verified."
