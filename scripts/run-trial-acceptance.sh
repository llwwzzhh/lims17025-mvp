#!/usr/bin/env bash
set -Eeuo pipefail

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
from sqlalchemy.engine import make_url
url = make_url(os.environ["DATABASE_URL"])
if url.host not in {"localhost", "127.0.0.1", "::1"}:
    raise SystemExit("Refusing acceptance run: PostgreSQL must be local/loopback.")
if not url.database or not any(token in url.database.lower() for token in ("trial", "e2e", "test")):
    raise SystemExit("Refusing acceptance run: database name must clearly identify a trial/e2e/test database.")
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
