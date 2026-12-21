#!/usr/bin/env bash
set -Eeuo pipefail
ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
TEMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TEMP_DIR"' EXIT
mkdir -p "$TEMP_DIR/bin"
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
cat > "$TEMP_DIR/bin/docker" <<'EOF'
#!/usr/bin/env bash
if [[ "$1" == "info" ]]; then exit 0; fi
if [[ "$1" == "compose" && "$2" == "config" && "$3" == "--quiet" ]]; then exit 0; fi
exit 1
EOF
cat > "$TEMP_DIR/bin/ss" <<'EOF'
#!/usr/bin/env bash
if [[ "$SS_MODE" == "exposed" ]]; then
  printf 'LISTEN 0 4096 0.0.0.0:5432 0.0.0.0:*\n'
fi
EOF
cat > "$TEMP_DIR/bin/curl" <<'EOF'
#!/usr/bin/env bash
printf '200'
EOF
chmod 700 "$TEMP_DIR/bin/"*
OUTPUT="$(env -u LIMS_PUBLIC_URL ENV_FILE="$TEMP_DIR/.env" SS_MODE=clear PATH="$TEMP_DIR/bin:$PATH" bash "$ROOT_DIR/scripts/preflight-production.sh" 2>&1)"
grep -Fq 'verified HTTPS endpoint responds (HTTP 200)' <<<"$OUTPUT"
grep -Fq 'Preflight passed.' <<<"$OUTPUT"
if grep -Fq '8dM4qZp7Vx2Nw6Kj9Rt3Hs5Yb1Lf0Qa4Pc8U' <<<"$OUTPUT" || grep -Fq '7cR9pL2xV5mN8qT1dF4hJ6kB0sW3yG9aE2u' <<<"$OUTPUT"; then
  echo "Preflight leaked a secret value." >&2
  exit 1
fi
if env -u LIMS_PUBLIC_URL ENV_FILE="$TEMP_DIR/.env" SS_MODE=exposed PATH="$TEMP_DIR/bin:$PATH" bash "$ROOT_DIR/scripts/preflight-production.sh" >"$TEMP_DIR/exposed.log" 2>&1; then
  echo "Preflight unexpectedly accepted a wildcard-bound PostgreSQL port." >&2
  exit 1
fi
grep -Fq 'sensitive port 5432 listens on wildcard interface' "$TEMP_DIR/exposed.log"
echo "Production preflight behavior tests passed."
