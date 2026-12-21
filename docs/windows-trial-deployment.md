# Windows laboratory trial deployment

> Scope: internal trial only. This is not a production deployment recipe, not an accreditation claim, and not permission to place real customer/test data in an unapproved environment.

## Prerequisites

1. A supported Windows 10/11 64-bit laboratory PC with virtualization enabled.
2. Docker Desktop for Windows installed and running, using the WSL 2 backend.
3. PowerShell 5.1 or later. The launcher uses only built-in PowerShell and Docker Compose v2.
4. Enough disk space for PostgreSQL and container images. Keep the PC on a managed network; do not expose database/API ports to the LAN.

## One-click trial start

1. Download/clone the approved feature branch to a local folder.
2. Start Docker Desktop and wait until its engine reports **Running**.
3. In File Explorer, open the project folder and double-click `scripts\start-lims-windows.cmd`.
4. The launcher creates `.env` only if it does not already exist, generates two independent random secrets, validates them, checks Docker, validates Compose, builds and starts the services, and waits up to five minutes for API and web health endpoints.
5. Default addresses (loopback only):
   - Web: http://localhost:5173
   - API health: http://localhost:8000/health/ready
   - API docs: http://localhost:8000/docs
6. The launcher does **not** create an administrator automatically. In the PowerShell window, run the printed command:
   `docker compose --project-name lims-trial --env-file .env exec api python -m app.bootstrap_admin`
   Enter a unique username, full name and password (12+ characters) interactively. Password input is hidden. Store the credential in the laboratory's approved password manager.
7. Sign in to the web UI using that administrator. Create a second appropriately authorized account for independent contract review; the contract creator cannot review their own contract.

## First-run initialization and baseline master data

1. After the launcher reports API and Web healthy, run the printed `app.bootstrap_admin` command once. It requires the database to be at the current Alembic head, prompts for username/full name/password without echoing the password, and rejects passwords shorter than 12 characters. It does not create a default account or print the password.
2. The API startup initializes the built-in role catalogue (administrator, quality manager, technical reviewer, report approver, technician and sample manager). Review role assignments and create separate named accounts through the authenticated user-management screen; do not share the initial administrator.
3. Generate empty, clearly labelled migration workbooks on the host:
   `python scripts/generate-master-data-templates.py --output-dir ./templates/master-data`
   The workbooks cover customers, equipment, personnel and test templates. They contain field guidance and explicitly synthetic examples, not real laboratory records.
4. Populate the templates only from approved existing laboratory registers. Run the import preview first; resolve every validation error and duplicate; then submit the import. Import is all-or-nothing and does not overwrite existing records. Imported personnel are inactive, imported equipment is out of service, and imported test templates are inactive until separately reviewed/approved.
5. Re-running the first-admin command after an administrator exists is refused; it does not create a second bootstrap administrator. Use authenticated user administration for later accounts.

The guarded acceptance runner executes the PostgreSQL-backed bootstrap test (first-admin creation and second-run refusal), then the full independent-laboratory workflow. It writes JUnit, summary JSON and phase-by-phase PASS/FAIL evidence; it then dumps the same synthetic workflow database, restores it to a separate database, compares every public table row count, restores the attachment archive and compares every file SHA-256. All evidence is labelled synthetic and is not real laboratory validation.

## Stop and restart

- Stop: `docker compose --project-name lims-trial --env-file .env down`
- Start again: double-click `scripts\start-lims-windows.cmd`.
- Preserve the named volumes if you need to keep trial data. Do not use `down -v` unless intentionally destroying the trial database and attachments.

## Isolated demonstration data (never real records)

The demo is a separate Compose project named `lims-demo`, with separate named volumes, database `lims_demo`, and ports 55173 (web), 58000 (API), 55432 (PostgreSQL). Start it with:
`powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\start-lims-windows.ps1 -Demo`
Create its administrator using the printed command, then run:
`powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\load-demo-data.ps1`

The seed creates only a clearly labelled fictional customer, a pending demo contract and an inactive template with no acceptance limits. It creates **no sample, measured value, result, report, calibration, validation or training record**. Demo seeding is blocked unless `LIMS_DEMO_MODE=1` and the database is the isolated `lims_demo` instance. Do not copy demo records into production or represent them as real laboratory evidence.

## Safety and operational boundaries

- The default trial binds PostgreSQL, API and web to loopback. Do not change bind addresses to expose the service on a shared network.
- Never commit `.env`, `.env.demo`, passwords, customer data or test exports.
- Trial databases and demo volumes are separate from each other, but are not a substitute for approved production backup, TLS, firewall, secrets management, access control, monitoring or restore testing.
- For production deployment, follow `docs/production-deployment-operations.md` and complete the release/quality approval gates first.
- The first administrator is created by the existing guarded interactive bootstrap after database migrations; there is no hard-coded default credential or unattended admin password.
