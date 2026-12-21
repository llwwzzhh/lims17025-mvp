#!/usr/bin/env bash
set -Eeuo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TEMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TEMP_DIR"' EXIT
mkdir -p "$TEMP_DIR/bin" "$TEMP_DIR/backups" "$TEMP_DIR/cache" "$TEMP_DIR/attachments"
export RESTIC_CALLS="$TEMP_DIR/restic-calls.log"

cat > "$TEMP_DIR/bin/docker" <<'EOF'
#!/usr/bin/env bash
cat >/dev/null
EOF
cat > "$TEMP_DIR/bin/restic" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$RESTIC_CALLS"
case "$1" in
  snapshots)
    if [[ "${RESTIC_MODE:-ok}" == "uninitialized" ]]; then
      echo "repository does not exist" >&2
      exit 1
    fi
    printf '[]\n'
    ;;
  backup)
    [[ "$*" == *"--tag lims"* && "$*" == *"--tag coordinated-db-attachments"* ]]
    ;;
  *)
    echo "Unexpected Restic command: $1" >&2
    exit 90
    ;;
esac
EOF
chmod 700 "$TEMP_DIR/bin/"*

printf 'synthetic-db-archive' > "$TEMP_DIR/backups/lims-database-20261221T000000Z.dump"
tar -czf "$TEMP_DIR/backups/lims-attachments-20261221T000000Z.tar.gz" -C "$TEMP_DIR/attachments" .
DB_SHA="$(sha256sum "$TEMP_DIR/backups/lims-database-20261221T000000Z.dump" | awk '{print $1}')"
ATTACH_SHA="$(sha256sum "$TEMP_DIR/backups/lims-attachments-20261221T000000Z.tar.gz" | awk '{print $1}')"
cat > "$TEMP_DIR/backups/lims-backup-20261221T000000Z.manifest" <<EOF
format=lims-backup-v1
database_file=lims-database-20261221T000000Z.dump
database_sha256=$DB_SHA
attachments_file=lims-attachments-20261221T000000Z.tar.gz
attachments_sha256=$ATTACH_SHA
EOF
printf '%s\n' 'test-only-restic-secret-do-not-print' > "$TEMP_DIR/restic-password"
chmod 600 "$TEMP_DIR/restic-password"

export PATH="$TEMP_DIR/bin:$PATH"
export RESTIC_REPOSITORY="s3:https://backup.example.invalid/lims"
export RESTIC_PASSWORD_FILE="$TEMP_DIR/restic-password"
export RESTIC_CACHE_DIR="$TEMP_DIR/cache"

if ! OUTPUT="$(bash -x "$ROOT_DIR/scripts/backup-lims-offsite-restic.sh" "$TEMP_DIR/backups/lims-backup-20261221T000000Z.manifest" 2>&1)"; then
  printf '%s\n' "$OUTPUT" >&2
  echo "Off-site backup test setup failed before its success assertions." >&2
  exit 1
fi
grep -Fq 'Encrypted off-site snapshot created' <<<"$OUTPUT" || { printf '%s\n' "$OUTPUT" >&2; echo "Expected successful encrypted snapshot confirmation was missing." >&2; exit 1; }
[[ "$(wc -l < "$RESTIC_CALLS")" -eq 3 ]]
sed -n '1p' "$RESTIC_CALLS" | grep -Fq 'snapshots --json'
sed -n '2p' "$RESTIC_CALLS" | grep -Fq 'backup --host'
sed -n '3p' "$RESTIC_CALLS" | grep -Fq 'snapshots --latest 1 --tag lims'
if grep -Eiq '(^| )(init|forget|prune)( |$)' "$RESTIC_CALLS"; then
  echo "Off-site upload unexpectedly initialized or pruned the repository." >&2
  exit 1
fi
if grep -Fq 'test-only-restic-secret-do-not-print' <<<"$OUTPUT" || grep -Fq 'test-only-restic-secret-do-not-print' "$RESTIC_CALLS"; then
  echo "Off-site backup leaked the repository password." >&2
  exit 1
fi

: > "$RESTIC_CALLS"
chmod 644 "$TEMP_DIR/restic-password"
if bash "$ROOT_DIR/scripts/backup-lims-offsite-restic.sh" "$TEMP_DIR/backups/lims-backup-20261221T000000Z.manifest" >"$TEMP_DIR/unsafe-password.log" 2>&1; then
  echo "Off-site backup accepted a broadly readable password file." >&2
  exit 1
fi
grep -Fq 'permissions must not grant group/other access' "$TEMP_DIR/unsafe-password.log"
[[ ! -s "$RESTIC_CALLS" ]]
chmod 600 "$TEMP_DIR/restic-password"

: > "$RESTIC_CALLS"
export RESTIC_MODE=uninitialized
if bash "$ROOT_DIR/scripts/backup-lims-offsite-restic.sh" "$TEMP_DIR/backups/lims-backup-20261221T000000Z.manifest" >"$TEMP_DIR/uninitialized.log" 2>&1; then
  echo "Off-site backup unexpectedly initialized or accepted a missing remote repository." >&2
  exit 1
fi
[[ "$(wc -l < "$RESTIC_CALLS")" -eq 1 ]]
grep -Fq 'snapshots --json' "$RESTIC_CALLS"
if grep -Eiq '(^| )(init|backup|forget|prune)( |$)' "$RESTIC_CALLS"; then
  echo "Off-site backup attempted a write against an uninitialized remote repository." >&2
  exit 1
fi
unset RESTIC_MODE
: > "$RESTIC_CALLS"

printf 'tampered' >> "$TEMP_DIR/backups/lims-attachments-20261221T000000Z.tar.gz"
if bash "$ROOT_DIR/scripts/backup-lims-offsite-restic.sh" "$TEMP_DIR/backups/lims-backup-20261221T000000Z.manifest" >"$TEMP_DIR/tamper.log" 2>&1; then
  echo "Off-site backup accepted a payload whose checksum no longer matches." >&2
  exit 1
fi
grep -Fq '附件 SHA-256 不匹配' "$TEMP_DIR/tamper.log"
[[ ! -s "$RESTIC_CALLS" ]]

echo "Encrypted off-site Restic backup behavior tests passed (verified payloads, secret permissions, no init/prune and no secret leakage)."
