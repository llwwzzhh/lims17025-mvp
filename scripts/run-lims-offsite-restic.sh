#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CONFIG_FILE="${LIMS_RESTIC_CONFIG:-/etc/lims/restic-backup.env}"

if [[ ! -f "$CONFIG_FILE" || -L "$CONFIG_FILE" ]]; then
  echo "Restic configuration must be a regular, non-symlink file: $CONFIG_FILE" >&2
  exit 1
fi
mode="$(stat -c '%a' "$CONFIG_FILE")"
if (( (8#$mode & 077) != 0 )); then
  echo "Restic configuration permissions must be 0600 or stricter." >&2
  exit 1
fi
if [[ "$(stat -c '%u' "$CONFIG_FILE")" != "0" ]]; then
  echo "Restic configuration must be owned by root." >&2
  exit 1
fi

# This file is executable shell input. Only source a root-owned, root-only,
# administrator-maintained configuration file. Never source user uploads.
set -a
# shellcheck source=/dev/null
source "$CONFIG_FILE"
set +a

: "${RESTIC_REPOSITORY:?RESTIC_REPOSITORY is required}"
: "${RESTIC_PASSWORD_FILE:?RESTIC_PASSWORD_FILE is required}"
[[ -f "$RESTIC_PASSWORD_FILE" && ! -L "$RESTIC_PASSWORD_FILE" ]] || {
  echo "Restic password file must exist and must not be a symlink." >&2
  exit 1
}
password_mode="$(stat -c '%a' "$RESTIC_PASSWORD_FILE")"
if (( (8#$password_mode & 077) != 0 )); then
  echo "Restic password file permissions must be 0600 or stricter." >&2
  exit 1
fi

if [[ $# -ne 1 ]]; then
  echo "Usage: $0 <verified-lims-backup.manifest>" >&2
  exit 2
fi

exec bash "$ROOT_DIR/scripts/backup-lims-offsite-restic.sh" "$1"
