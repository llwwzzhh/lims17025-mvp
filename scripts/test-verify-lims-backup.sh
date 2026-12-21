#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VERIFY="$ROOT_DIR/scripts/verify-lims-backup.sh"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT
mkdir -p "$TMP_DIR/bin" "$TMP_DIR/attachments"
cat > "$TMP_DIR/bin/docker" <<'DOCKER'
#!/usr/bin/env bash
set -Eeuo pipefail
case "$*" in
  *"pg_restore --list"*)
    cat >/dev/null
    ;;
  *"tar -tzf -"*)
    if [[ -n "${FAKE_TAR_LIST:-}" ]]; then
      printf '%s\n' "$FAKE_TAR_LIST"
    else
      tar -tzf -
    fi
    ;;
  *)
    echo "unexpected docker invocation: $*" >&2
    exit 2
    ;;
esac
DOCKER
chmod 700 "$TMP_DIR/bin/docker"
export PATH="$TMP_DIR/bin:$PATH"

printf 'synthetic postgres archive\n' > "$TMP_DIR/lims-database-20261221T000000Z.dump"
printf 'attachment probe\n' > "$TMP_DIR/attachments/probe.txt"
tar -czf "$TMP_DIR/lims-attachments-20261221T000000Z.tar.gz" -C "$TMP_DIR/attachments" .
DB_NAME="lims-database-20261221T000000Z.dump"
ATTACH_NAME="lims-attachments-20261221T000000Z.tar.gz"
DB_SHA="$(sha256sum "$TMP_DIR/$DB_NAME" | awk '{print $1}')"
ATTACH_SHA="$(sha256sum "$TMP_DIR/$ATTACH_NAME" | awk '{print $1}')"
cat > "$TMP_DIR/lims-backup-20261221T000000Z.manifest" <<EOF
format=lims-backup-v1
created_at_utc=20261221T000000Z
git_revision=synthetic-test
database_file=$DB_NAME
database_sha256=$DB_SHA
attachments_file=$ATTACH_NAME
attachments_sha256=$ATTACH_SHA
EOF

bash "$VERIFY" "$TMP_DIR/lims-backup-20261221T000000Z.manifest"
if FAKE_TAR_LIST="../escape.txt" bash "$VERIFY" "$TMP_DIR/lims-backup-20261221T000000Z.manifest" >/dev/null 2>&1; then
  echo "Unsafe parent-directory archive entry was accepted." >&2
  exit 1
fi
if FAKE_TAR_LIST="/etc/passwd" bash "$VERIFY" "$TMP_DIR/lims-backup-20261221T000000Z.manifest" >/dev/null 2>&1; then
  echo "Unsafe absolute archive entry was accepted." >&2
  exit 1
fi
echo "PASS: backup verification accepts safe archives and rejects path traversal and absolute attachment paths."
