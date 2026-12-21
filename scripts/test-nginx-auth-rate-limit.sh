#!/usr/bin/env bash
set -Eeuo pipefail
IMAGE="${1:-lims17025-mvp-web}"
NAME="lims-nginx-rate-test-$$"
PORT="${LIMS_NGINX_TEST_PORT:-18080}"
cleanup() {
  docker rm -f "$NAME" >/dev/null 2>&1 || true
}
trap cleanup EXIT
command -v docker >/dev/null
command -v curl >/dev/null
docker run --rm -d --name "$NAME" --add-host api:127.0.0.1 -p "127.0.0.1:$PORT:8080" "$IMAGE" sh -c 'busybox httpd -f -p 127.0.0.1:8000 -h /usr/share/nginx/html >/tmp/lims-rate-upstream.log 2>&1 & exec nginx -g "daemon off;"' >/dev/null
READY=0
for attempt in {1..30}; do
  if curl --silent --output /dev/null "http://127.0.0.1:$PORT/health"; then READY=1; break; fi
  sleep 1
done
if [[ "$READY" -ne 1 ]]; then docker logs "$NAME" >&2; echo "Nginx rate-limit test container did not become ready." >&2; exit 1; fi
RATE_LIMITED=0
for attempt in {1..12}; do
  status="$(curl --silent --output /dev/null --write-out '%{http_code}' --request POST "http://127.0.0.1:$PORT/api/auth/token")"
  if [[ "$status" == "429" ]]; then RATE_LIMITED=1; break; fi
done
if [[ "$RATE_LIMITED" -ne 1 ]]; then
  docker logs "$NAME" >&2
  echo "Authentication ingress did not return HTTP 429 after a burst of requests." >&2
  exit 1
fi
echo "Nginx authentication rate-limit behavior passed (HTTP 429 observed)."
