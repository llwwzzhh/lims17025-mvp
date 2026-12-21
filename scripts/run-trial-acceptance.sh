#!/usr/bin/env bash
set -Eeuo pipefail
export PYTHONPATH="${PYTHONPATH:-}:backend"

# Non-destructive acceptance runner for a disposable PostgreSQL test database.
# It never creates or drops a database and refuses production/remote DB targets.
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

mkdir -p artifacts/trial-acceptance
export LIMS_RUN_E2E=1
export LIMS_TRIAL_ACCEPTANCE_STEPS_PATH="$PWD/artifacts/trial-acceptance/business-steps.json"
export PYTHONPATH="${PYTHONPATH:-}:backend"
(
  cd backend
  alembic upgrade head
  pytest -q tests/test_bootstrap_admin.py tests/test_independent_laboratory_e2e.py \
    --junitxml=../artifacts/trial-acceptance/junit.xml
)
bash scripts/verify-trial-acceptance-backup-restore.sh
python scripts/summarize-trial-acceptance.py artifacts/trial-acceptance/junit.xml artifacts/trial-acceptance/summary.json
echo "Acceptance evidence: artifacts/trial-acceptance/"
