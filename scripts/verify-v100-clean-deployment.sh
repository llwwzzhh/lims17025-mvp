#!/usr/bin/env bash
set -Eeuo pipefail

# Verify the immutable v1.0.0 tag in a fresh worktree and isolated Compose project.
# This is a disposable CI deployment only; it never touches a production volume.
EXPECTED_COMMIT="2dace59c1aecac4436e2604c0d2c366fa4d7a2ca"
TAG="v1.0.0"
ROOT="$(git rev-parse --show-toplevel)"
WORKTREE="$(mktemp -d "${TMPDIR:-/tmp}/lims-v100-clean.XXXXXX")"
ENV_FILE="$WORKTREE/.env"
PROJECT="lims-v100-clean-$RANDOM-$$"
WORKTREE_ADDED=0

cleanup() {
  if docker compose --project-name "$PROJECT" --env-file "$ENV_FILE" -f "$WORKTREE/docker-compose.yml" down --volumes --remove-orphans >/dev/null 2>&1; then
    echo "CLEANUP: isolated Compose project $PROJECT stopped and its disposable volumes removed."
  else
    echo "WARNING: isolated Compose cleanup reported an error for $PROJECT." >&2
  fi
  if [[ "$WORKTREE_ADDED" == "1" ]]; then
    if git -C "$ROOT" worktree remove --force "$WORKTREE" >/dev/null 2>&1 && [[ ! -e "$WORKTREE" ]]; then
      echo "CLEANUP: detached v1.0.0 worktree removed."
    else
      echo "WARNING: detached v1.0.0 worktree could not be fully removed." >&2
    fi
  fi
  rm -rf "$WORKTREE"
  [[ ! -e "$WORKTREE" ]] && echo "CLEANUP: temporary deployment directory removed."
}
trap cleanup EXIT

git -C "$ROOT" fetch --no-tags origin "refs/tags/$TAG:refs/tags/$TAG"
TAG_COMMIT="$(git -C "$ROOT" rev-parse "$TAG^{commit}")"
[[ "$TAG_COMMIT" == "$EXPECTED_COMMIT" ]] || {
  echo "Unexpected $TAG commit: $TAG_COMMIT (expected $EXPECTED_COMMIT)" >&2
  exit 1
}

git -C "$ROOT" worktree add --detach "$WORKTREE" "$TAG_COMMIT"
WORKTREE_ADDED=1
[[ "$(git -C "$WORKTREE" rev-parse HEAD)" == "$EXPECTED_COMMIT" ]]
[[ "$(cat "$WORKTREE/VERSION")" == "1.0.0" ]]

DB_SECRET="$(openssl rand -hex 32)"
JWT_SECRET_VALUE="$(openssl rand -hex 32)"
cat > "$ENV_FILE" <<EOF
ENVIRONMENT=production
POSTGRES_DB=lims
POSTGRES_USER=lims
POSTGRES_PASSWORD=$DB_SECRET
JWT_SECRET=$JWT_SECRET_VALUE
POSTGRES_BIND=127.0.0.1
API_BIND=127.0.0.1
WEB_BIND=127.0.0.1
POSTGRES_PORT=55432
API_PORT=58000
WEB_PORT=55173
EOF
chmod 600 "$ENV_FILE"

docker compose --project-name "$PROJECT" --env-file "$ENV_FILE" -f "$WORKTREE/docker-compose.yml" config --quiet
docker compose --project-name "$PROJECT" --env-file "$ENV_FILE" -f "$WORKTREE/docker-compose.yml" up -d --build

ready=0
for attempt in {1..90}; do
  if docker compose --project-name "$PROJECT" --env-file "$ENV_FILE" -f "$WORKTREE/docker-compose.yml" exec -T api python -c 'from urllib.request import urlopen; assert urlopen("http://127.0.0.1:8000/health/live", timeout=3).status == 200; assert urlopen("http://127.0.0.1:8000/health/ready", timeout=3).status == 200' >/dev/null 2>&1; then
    ready=1
    break
  fi
  sleep 2
done
[[ "$ready" == "1" ]] || {
  docker compose --project-name "$PROJECT" --env-file "$ENV_FILE" -f "$WORKTREE/docker-compose.yml" logs --no-color
  echo "Clean v1.0.0 API did not become ready." >&2
  exit 1
}

docker compose --project-name "$PROJECT" --env-file "$ENV_FILE" -f "$WORKTREE/docker-compose.yml" exec -T web wget -q -O /dev/null http://127.0.0.1:8080/health
docker compose --project-name "$PROJECT" --env-file "$ENV_FILE" -f "$WORKTREE/docker-compose.yml" exec -T web wget -q -O /dev/null http://127.0.0.1:8080/
REVISION="$(docker compose --project-name "$PROJECT" --env-file "$ENV_FILE" -f "$WORKTREE/docker-compose.yml" exec -T db sh -ec 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "SELECT version_num FROM alembic_version"')"
[[ -n "$REVISION" ]]
echo "PASS: immutable $TAG ($TAG_COMMIT) deployed from a fresh worktree; API live/ready, web health/root and database migration revision $REVISION verified."
