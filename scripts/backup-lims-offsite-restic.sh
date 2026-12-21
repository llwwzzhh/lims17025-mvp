#!/usr/bin/env bash
set -Eeuo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MANIFEST="${1:-}"
if [[ -z "$MANIFEST" ]]; then
  echo "Usage: $0 <verified-lims-backup.manifest>" >&2
  exit 2
fi
MANIFEST="$(realpath "$MANIFEST")"
[[ -f "$MANIFEST" && -s "$MANIFEST" ]] || { echo "Backup manifest is missing or empty." >&2; exit 1; }
for command in restic sha256sum awk stat; do
  command -v "$command" >/dev/null 2>&1 || { echo "Missing required command: $command" >&2; exit 1; }
done
: "${RESTIC_REPOSITORY:?Set RESTIC_REPOSITORY to the approved off-site repository}"
: "${RESTIC_PASSWORD_FILE:?Set RESTIC_PASSWORD_FILE to a secret-managed password file}"
[[ -f "$RESTIC_PASSWORD_FILE" && ! -L "$RESTIC_PASSWORD_FILE" ]] || { echo "RESTIC_PASSWORD_FILE must be a regular non-symlink file." >&2; exit 1; }
mode="$(stat -c '%a' "$RESTIC_PASSWORD_FILE")"
(( (8#$mode & 077) == 0 )) || { echo "RESTIC_PASSWORD_FILE permissions must not grant group/other access (use chmod 600)." >&2; exit 1; }
VERIFY_SCRIPT="$ROOT_DIR/scripts/verify-lims-backup.sh"
[[ -f "$VERIFY_SCRIPT" && -r "$VERIFY_SCRIPT" && ! -L "$VERIFY_SCRIPT" ]] || { echo "Local LIMS backup verifier is missing, unreadable, or a symlink." >&2; exit 1; }
bash "$VERIFY_SCRIPT" "$MANIFEST"
read_value() { awk -F= -v key="$1" '$1 == key {sub(/^[^=]*=/, ""); print; exit}' "$MANIFEST"; }
DB_NAME="$(read_value database_file)"
ATTACH_NAME="$(read_value attachments_file)"
BACKUP_DIR="$(dirname "$MANIFEST")"
DB_FILE="$BACKUP_DIR/$DB_NAME"
ATTACH_FILE="$BACKUP_DIR/$ATTACH_NAME"
[[ -s "$DB_FILE" && -s "$ATTACH_FILE" ]] || { echo "Manifest-referenced backup payload is missing." >&2; exit 1; }
export RESTIC_REPOSITORY RESTIC_PASSWORD_FILE
export RESTIC_CACHE_DIR="${RESTIC_CACHE_DIR:-$ROOT_DIR/.restic-cache}"
mkdir -p "$RESTIC_CACHE_DIR"
chmod 700 "$RESTIC_CACHE_DIR"
# Deliberately do not initialize, forget, or prune the remote repository.
# Repository initialization and retention changes require separate approval.
restic snapshots --json >/dev/null
restic backup --host "${RESTIC_HOST:-$(hostname -f)}" --tag lims --tag coordinated-db-attachments "$MANIFEST" "$DB_FILE" "$ATTACH_FILE"
restic snapshots --latest 1 --tag lims
echo "Encrypted off-site snapshot created. Verify restoration in an isolated target; upload success is not a restore test."
