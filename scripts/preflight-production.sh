#!/usr/bin/env bash
set -Eeuo pipefail
ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT_DIR"
ENV_FILE="${ENV_FILE:-$ROOT_DIR/.env}"
PUBLIC_URL="${LIMS_PUBLIC_URL-}"
FAILURES=0
fail() { echo "FAIL: $1" >&2; FAILURES=$((FAILURES + 1)); }
pass() { echo "PASS: $1"; }
read_env() { awk -F= -v key="$1" '$1 == key {sub(/^[^=]*=/, ""); sub(/\r$/, ""); print; exit}' "$ENV_FILE"; }
if [[ ! -f "$ENV_FILE" || -L "$ENV_FILE" ]]; then echo "FAIL: .env must be a regular non-symlink file" >&2; exit 1; fi
mode="$(stat -c '%a' "$ENV_FILE")"
if (( (8#$mode & 077) == 0 )); then pass ".env permissions restricted"; else fail ".env is group/other readable; run chmod 600 .env"; fi
if git check-ignore -q .env && ! git ls-files --error-unmatch .env >/dev/null 2>&1; then pass ".env ignored and not tracked"; else fail ".env is not safely excluded from version control"; fi
environment="$(read_env ENVIRONMENT)"
db_password="$(read_env POSTGRES_PASSWORD)"
jwt_secret="$(read_env JWT_SECRET)"
postgres_bind="$(read_env POSTGRES_BIND)"
api_bind="$(read_env API_BIND)"
web_bind="$(read_env WEB_BIND)"
[[ "$environment" == "production" || "$environment" == "prod" ]] && pass "production mode" || fail "ENVIRONMENT must be production"
if (( $(expr length "$db_password") >= 32 )) && [[ "$db_password" != *replace-with* && "$db_password" != *change-me* ]]; then pass "database secret non-placeholder and long enough"; else fail "POSTGRES_PASSWORD must be unique and at least 32 characters"; fi
if (( $(expr length "$jwt_secret") >= 32 )) && [[ "$jwt_secret" != *replace-with* && "$jwt_secret" != *change-me* ]]; then pass "JWT secret non-placeholder and long enough"; else fail "JWT_SECRET must be unique and at least 32 characters"; fi
unset db_password jwt_secret
for entry in "POSTGRES_BIND:$postgres_bind" "API_BIND:$api_bind" "WEB_BIND:$web_bind"; do
  name="${entry%%:*}"; value="${entry#*:}"
  [[ -z "$value" ]] && value="127.0.0.1"
  if [[ "$value" == "127.0.0.1" ]]; then pass "$name loopback bound"; else fail "$name must bind to 127.0.0.1 behind TLS ingress"; fi
done
if docker info >/dev/null 2>&1; then pass "Docker daemon reachable"; else fail "Docker daemon unavailable"; fi
if docker compose config --quiet; then pass "Compose configuration valid"; else fail "Compose configuration invalid"; fi
if command -v ss >/dev/null 2>&1; then
  listeners="$(ss -lntH 2>/dev/null || true)"
  exposed=0
  for port in 5432 8000 5173; do
    if grep -E "(0.0.0.0|\*|\[::\]):$port([[:space:]]|$)" <<<"$listeners" >/dev/null; then fail "sensitive port $port listens on wildcard interface"; exposed=1; fi
  done
  (( exposed == 0 )) && pass "database/API/web ports are not wildcard-bound"
else
  fail "ss is required to inspect listening sockets"
fi
[[ -z "$PUBLIC_URL" ]] && PUBLIC_URL="$(read_env LIMS_PUBLIC_URL)"
if [[ "$PUBLIC_URL" == https://* ]] && command -v curl >/dev/null 2>&1; then
  code="$(curl --proto '=https' --tlsv1.2 --silent --show-error --output /dev/null --write-out '%{http_code}' --max-time 15 "$PUBLIC_URL" 2>/dev/null || true)"
  if [[ "$code" =~ ^[23][0-9][0-9]$ ]]; then pass "verified HTTPS endpoint responds (HTTP $code)"; else fail "HTTPS/TLS probe failed or returned HTTP $code"; fi
else
  fail "set LIMS_PUBLIC_URL or .env LIMS_PUBLIC_URL to the deployed https:// URL"
fi
if (( FAILURES > 0 )); then echo "Production preflight failed: $FAILURES finding(s)." >&2; exit 1; fi
echo "Preflight passed. Manual firewall, reverse-proxy, identity and release approvals remain mandatory."
