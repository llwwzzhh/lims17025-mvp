#!/usr/bin/env bash
set -Eeuo pipefail
export PYTHONPATH="${PYTHONPATH:-}:backend"

# Non-destructive acceptance runner for a disposable PostgreSQL test database.
# It never creates or drops a database and refuses production/remote DB targets.
ARTIFACT_DIR="$PWD/artifacts/trial-acceptance"
JUNIT_PATH="$ARTIFACT_DIR/junit.xml"
SUMMARY_PATH="$ARTIFACT_DIR/summary.json"
STEPS_PATH="$ARTIFACT_DIR/business-steps.json"
mkdir -p "$ARTIFACT_DIR"
export LIMS_TRIAL_ACCEPTANCE_STEPS_PATH="$STEPS_PATH"

finalize() {
  local runner_exit_code=$?
  trap - EXIT
  if ! python scripts/summarize-trial-acceptance.py \
    "$JUNIT_PATH" "$SUMMARY_PATH" "$STEPS_PATH" "$runner_exit_code"; then
    if [[ "$runner_exit_code" -eq 0 ]]; then runner_exit_code=1; fi
  fi
  echo "Acceptance evidence: $ARTIFACT_DIR/"
  exit "$runner_exit_code"
}
trap finalize EXIT

: "${DATABASE_URL:?Set DATABASE_URL to a disposable local PostgreSQL database}"
: "${LIMS_TRIAL_ACCEPTANCE_ALLOW_DB_WRITE:?Set LIMS_TRIAL_ACCEPTANCE_ALLOW_DB_WRITE=1 explicitly}"

if [[ "$LIMS_TRIAL_ACCEPTANCE_ALLOW_DB_WRITE" != "1" ]]; then
  echo "Refusing: explicit disposable-database opt-in is required." >&2
  exit 2
fi

python - <<'PY'
import os
from app.trial_acceptance_safety import validate_disposable_database_url
url = validate_disposable_database_url(os.environ["DATABASE_URL"])
print(f"Accepted disposable target: {url.host}/{url.database}")
PY

export LIMS_RUN_E2E=1
(
  cd backend
  alembic upgrade head
  pytest -q tests/test_bootstrap_admin.py tests/test_independent_laboratory_e2e.py \
    --junitxml=../artifacts/trial-acceptance/junit.xml
)
bash scripts/verify-trial-acceptance-backup-restore.sh
