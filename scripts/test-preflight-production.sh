#!/usr/bin/env bash
set -Eeuo pipefail
ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
TEMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TEMP_DIR"' EXIT
mkdir -p "$TEMP_DIR/bin"

write_env() {
  cat > "$TEMP_DIR/.env" <<'EOF'
ENVIRONMENT=production
POSTGRES_PASSWORD=8dM4qZp7Vx2Nw6Kj9Rt3Hs5Yb1Lf0Qa4Pc8U
JWT_SECRET=7cR9pL2xV5mN8qT1dF4hJ6kB0sW3yG9aE2u
POSTGRES_BIND=127.0.0.1
API_BIND=127.0.0.1
WEB_BIND=127.0.0.1
LIMS_PUBLIC_URL=https://lims.example.invalid
EOF
  chmod 600 "$TEMP_DIR/.env"
}
write_env

cat > "$TEMP_DIR/bin/docker" <<'EOF'
#!/usr/bin/env bash
if [[ "$1" == "info" ]]; then exit 0; fi
if [[ "$1" == "compose" && "$2" == "config" && "$3" == "--quiet" ]]; then exit 0; fi
exit 1
EOF
cat > "$TEMP_DIR/bin/ss" <<'EOF'
#!/usr/bin/env bash
case "${SS_MODE:-clear}" in
  clear) ;;
  exposed-db) printf 'LISTEN 0 4096 0.0.0.0:5432 0.0.0.0:*\n' ;;
  exposed-api) printf 'LISTEN 0 4096 *:8000 *:*\n' ;;
  exposed-web) printf 'LISTEN 0 4096 [::]:5173 [::]:*\n' ;;
  exposed-all)
    printf 'LISTEN 0 4096 0.0.0.0:5432 0.0.0.0:*\n'
    printf 'LISTEN 0 4096 *:8000 *:*\n'
    printf 'LISTEN 0 4096 [::]:5173 [::]:*\n'
    ;;
  *) exit 2 ;;
esac
EOF
cat > "$TEMP_DIR/bin/curl" <<'EOF'
#!/usr/bin/env bash
if [[ "${CURL_MODE:-ok}" == "fail" ]]; then exit 7; fi
printf '%s' "${CURL_STATUS:-200}"
EOF
chmod 700 "$TEMP_DIR/bin/"*

run_preflight() {
  env -u LIMS_PUBLIC_URL ENV_FILE="$TEMP_DIR/.env" SS_MODE="${SS_MODE:-clear}" \
    CURL_MODE="${CURL_MODE:-ok}" CURL_STATUS="${CURL_STATUS:-200}" \
    PATH="$TEMP_DIR/bin:$PATH" bash "$ROOT_DIR/scripts/preflight-production.sh" "$@"
}
expect_failure() {
  local label="$1"; shift
  if "$@" >"$TEMP_DIR/failure.log" 2>&1; then
    echo "Preflight unexpectedly passed: $label" >&2
    exit 1
  fi
}

OUTPUT="$(run_preflight 2>&1)"
grep -Fq 'verified HTTPS endpoint responds (HTTP 200)' <<<"$OUTPUT"
grep -Fq 'Preflight passed.' <<<"$OUTPUT"
if grep -Fq '8dM4qZp7Vx2Nw6Kj9Rt3Hs5Yb1Lf0Qa4Pc8U' <<<"$OUTPUT" || grep -Fq '7cR9pL2xV5mN8qT1dF4hJ6kB0sW3yG9aE2u' <<<"$OUTPUT"; then
  echo "Preflight leaked a secret value." >&2
  exit 1
fi

for mode in exposed-db exposed-api exposed-web exposed-all; do
  if SS_MODE="$mode" run_preflight >"$TEMP_DIR/$mode.log" 2>&1; then
    echo "Preflight unexpectedly accepted wildcard listeners: $mode" >&2
    exit 1
  fi
done
grep -Fq 'sensitive port 5432 listens on wildcard interface' "$TEMP_DIR/exposed-db.log"
grep -Fq 'sensitive port 8000 listens on wildcard interface' "$TEMP_DIR/exposed-api.log"
grep -Fq 'sensitive port 5173 listens on wildcard interface' "$TEMP_DIR/exposed-web.log"

# Weak or placeholder secrets must fail closed without disclosing their values.
sed -i 's/POSTGRES_PASSWORD=.*/POSTGRES_PASSWORD=change-me/' "$TEMP_DIR/.env"
if run_preflight >"$TEMP_DIR/weak-secret.log" 2>&1; then
  echo "Preflight unexpectedly accepted a placeholder database secret." >&2
  exit 1
fi
grep -Fq 'POSTGRES_PASSWORD must be unique and at least 32 characters' "$TEMP_DIR/weak-secret.log"
if grep -Fq 'change-me' "$TEMP_DIR/weak-secret.log"; then
  echo "Preflight leaked a placeholder secret value." >&2
  exit 1
fi
write_env

# Group/world-readable environment files must fail.
chmod 644 "$TEMP_DIR/.env"
if run_preflight >"$TEMP_DIR/perms.log" 2>&1; then
  echo "Preflight unexpectedly accepted a broadly readable .env." >&2
  exit 1
fi
grep -Fq '.env is group/other readable' "$TEMP_DIR/perms.log"
chmod 600 "$TEMP_DIR/.env"

# A failed TLS probe and a missing HTTPS URL must fail closed.
if CURL_MODE=fail run_preflight >"$TEMP_DIR/tls.log" 2>&1; then
  echo "Preflight unexpectedly accepted a failed TLS probe." >&2
  exit 1
fi
grep -Fq 'HTTPS/TLS probe failed' "$TEMP_DIR/tls.log"
sed -i '/^LIMS_PUBLIC_URL=/d' "$TEMP_DIR/.env"
if run_preflight >"$TEMP_DIR/no-url.log" 2>&1; then
  echo "Preflight unexpectedly accepted a missing public HTTPS URL." >&2
  exit 1
fi
grep -Fq 'set LIMS_PUBLIC_URL' "$TEMP_DIR/no-url.log"

# Symlinked environment files are rejected before their contents are read.
ln -s "$TEMP_DIR/.env" "$TEMP_DIR/.env-link"
if ENV_FILE="$TEMP_DIR/.env-link" PATH="$TEMP_DIR/bin:$PATH" bash "$ROOT_DIR/scripts/preflight-production.sh" >"$TEMP_DIR/symlink.log" 2>&1; then
  echo "Preflight unexpectedly accepted a symlinked .env." >&2
  exit 1
fi
grep -Fq '.env must be a regular non-symlink file' "$TEMP_DIR/symlink.log"

echo "Production preflight behavior tests passed (TLS, secrets, permissions, symlinks and all exposed service ports)."
