# Production deployment and operations runbook

This runbook describes a controlled single-laboratory Docker Compose deployment. It does not make the application ISO/IEC 17025 validated or CNAS accredited. Complete the controlled release checklist and intended-use validation before authorizing laboratory production use.

## 1. Host and access prerequisites

- Use a maintained Linux host with Docker Engine and the Docker Compose v2 plugin.
- Provide persistent, monitored storage for the `postgres_data` and `lims_attachments` named volumes.
- Restrict host administration and Docker socket access to authorized operators.
- Place a TLS-terminating reverse proxy or managed ingress in front of the web service for remote access. Keep PostgreSQL and the API private; do not publish PostgreSQL to the internet.
- Configure host time synchronization, disk-capacity alerts, log retention, firewall rules and encrypted off-host backup storage.

The Compose defaults bind PostgreSQL, API and web ports to loopback. Preserve these defaults when a host-level reverse proxy connects locally. The frontend is built as static assets and served by an unprivileged Nginx container; `/api/` is reverse-proxied internally to the API service.

## 2. Prepare production secrets

From the repository root:

```bash
umask 077
cp .env.example .env
chmod 600 .env
openssl rand -hex 32
openssl rand -hex 32
```

Use the first generated value as `POSTGRES_PASSWORD` and the second as `JWT_SECRET`. Edit `.env` and set at least:

```dotenv
ENVIRONMENT=production
POSTGRES_DB=lims
POSTGRES_USER=lims
POSTGRES_PASSWORD=<unique-random-database-secret>
JWT_SECRET=<unique-random-secret-at-least-32-characters>
POSTGRES_BIND=127.0.0.1
API_BIND=127.0.0.1
WEB_BIND=127.0.0.1
POSTGRES_PORT=5432
API_PORT=8000
WEB_PORT=5173
```

Do not use the example placeholders or the development-only JWT secret. Keep `.env` out of source control and backups accessible to ordinary users. Store recovery copies of secrets in the organization's approved secrets manager. Rotating the JWT secret invalidates existing access tokens; plan the change with users.

## 3. Pre-deployment gates

1. Record the exact release commit, approved change record and release authority.
2. Confirm Backend, Frontend and Containers CI jobs passed on that exact commit.
3. Review dependency/security findings and the release-deployment checklist.
4. Verify sufficient free disk space for database, attachment volume, image layers and temporary backups.
5. Create and verify a full database-plus-attachment backup:

   ```bash
   bash scripts/backup-lims.sh
   MANIFEST="$(find backups -maxdepth 1 -type f -name 'lims-backup-*.manifest' -print | sort | tail -n 1)"
   test -n "$MANIFEST"
   bash scripts/verify-lims-backup.sh "$MANIFEST"
   ```

6. Copy the manifest, database archive and attachment archive to access-controlled off-host storage. Protect them as confidential laboratory/customer records.
7. Confirm that a recent isolated restore drill has succeeded. Archive verification alone is not a restore drill.

## 4. Build and start

Validate the Compose configuration, then build and start the services:

```bash
docker compose config --quiet
docker compose build --pull
docker compose up -d
docker compose ps
```

The API container waits for PostgreSQL and the attachment-volume initialization service, applies Alembic migrations, then starts FastAPI. Do not run `Base.metadata.create_all` or manually edit the database schema.

Check the service health endpoints:

```bash
curl -fsS http://127.0.0.1:5173/health
curl -fsS http://127.0.0.1:8000/health/live
curl -fsS http://127.0.0.1:8000/health/ready
```

The web service health endpoint confirms Nginx is serving; API readiness confirms the application can reach its database. Review startup and migration logs:

```bash
docker compose logs --tail=200 db api web
```

If a health check fails, do not enable user traffic. Preserve logs, inspect database connectivity, volume ownership and migration output, then resolve the failure under change control.

## 5. Initial administrator and access control

After the API is healthy, create the initial administrator through the interactive bootstrap command:

```bash
docker compose exec api python -m app.bootstrap_admin
```

Follow the prompts; do not place administrator passwords in shell history, source code or this runbook. Sign in and immediately verify:

- the administrator account is controlled by an authorized named person;
- each staff account is individual (no shared operator accounts);
- least-privilege roles are assigned for sample receipt, testing, technical review, report approval, quality management and audit access;
- the report author, technical reviewer and report approver are independent where required;
- access to customer records, confidential files, audit logs and administrative functions is restricted and periodically reviewed.

This deployment is for one internal independent laboratory. It is not a customer-facing multi-tenant portal. Do not give customers direct accounts or expose customer data externally without implementing customer principals and customer-scoped authorization.

## 6. Reverse proxy and transport security

Terminate HTTPS at the organization's maintained reverse proxy. Enforce modern TLS, redirect HTTP to HTTPS, apply request-size/time limits compatible with the 20 MiB import limit, and restrict administrative routes and API documentation according to the organization's policy. Forward the original host and scheme headers. Do not change the Compose bind addresses to a public interface merely to make remote access work; let the reverse proxy be the controlled ingress.

The Nginx frontend proxies `/api/` to the internal API container and supports client-side route fallback. Do not configure a public proxy route directly to PostgreSQL.

## 7. Routine operation

Daily/continuous:
- monitor database/API/web health, host disk space, database volume growth and attachment volume growth;
- review API errors, failed imports, report generation/delivery failures and authorization denials;
- verify the last successful backup manifest and off-host copy;
- investigate unusual administrator activity and audit-log gaps.

Per release:
- repeat the pre-deployment backup and verification;
- deploy the reviewed immutable commit;
- verify migration revision and health;
- execute controlled synthetic smoke tests for customer/contract association, sample receipt, task execution, import, report PDF and audit trail;
- record the deployment outcome in the release checklist.

Backups contain confidential customer and laboratory evidence. Encrypt them at rest and in transit, limit access, define retention and disposal periods, and test restoration in an isolated environment. Run `bash scripts/backup-lims.sh` and `bash scripts/verify-lims-backup.sh <manifest>`; use [PostgreSQL backup and restore](backup-restore.md) for the isolation restore procedure.

## 8. Stop, upgrade and recovery

Stop services without deleting persistent data:

```bash
docker compose stop
```

Start them again:

```bash
docker compose up -d
```

Never use `docker compose down --volumes` in a production environment; it deletes persistent database and attachment volumes. Do not downgrade a production database to roll back an application image unless a separately approved, tested reverse-migration and data-recovery plan explicitly permits it. If a migration has changed data, prefer a reviewed forward fix or a coordinated restore into a separately verified target. Never overwrite the production database as an exploratory recovery step.

## 9. Scheduled coordinated backups (systemd)

The repository includes a daily systemd timer for the full database-plus-attachment backup. The timer runs at 02:00 host-local time with up to 15 minutes of randomized delay. The service uses the existing `scripts/backup-lims.sh` workflow, writes a protected manifest and archives to `/srv/lims-backups`, and preserves the API's pre-backup running state. The API is stopped during the coordinated snapshot, so choose a low-activity window and notify laboratory users.

Install on a Linux host where the repository is deployed at `/opt/lims17025-mvp` and Docker Engine is managed by `docker.service`:

```bash
sudo install -d -o root -g root -m 0700 /srv/lims-backups
sudo install -m 0644 ops/systemd/lims-backup.service /etc/systemd/system/lims-backup.service
sudo install -m 0644 ops/systemd/lims-backup.timer /etc/systemd/system/lims-backup.timer
sudo systemd-analyze verify /etc/systemd/system/lims-backup.service /etc/systemd/system/lims-backup.timer
sudo systemctl daemon-reload
sudo systemctl enable --now lims-backup.timer
sudo systemctl list-timers lims-backup.timer
```

If the repository is installed elsewhere, update `WorkingDirectory` and `ExecStart` in the service unit before enabling the timer. Verify the configured host timezone and backup window. Run one controlled initial backup and inspect the result:

```bash
sudo systemctl start lims-backup.service
sudo systemctl status lims-backup.service --no-pager
sudo journalctl -u lims-backup.service --since today --no-pager
sudo find /srv/lims-backups -maxdepth 1 -type f -printf '%f %s bytes\\n'
```

The service runs as root because access to the Docker daemon socket is effectively root-level access on the host. Keep unit files, repository deployment permissions and Docker socket access restricted to trusted administrators. The backup directory is root-only by default. The backup script requires the Linux `flock` utility (normally provided by `util-linux`) and takes a non-blocking lock in the backup directory, so a scheduled run and a manually started run cannot write the same timestamped artifacts concurrently; a second run exits safely while the first is active. This timer does not encrypt or replicate backups off-host, prune old backups, or prove recoverability; configure approved encrypted off-host replication and retention separately, and continue periodic isolated restore drills. Do not add destructive retention cleanup to this service without a separately approved retention policy.

To disable scheduled execution without deleting backups:

```bash
sudo systemctl disable --now lims-backup.timer
```

## 10. Operational controls not supplied by this repository

The repository supplies Compose services, container health checks, Alembic startup migrations, backup generation/verification scripts and CI isolated restore probes. The deploying organization must still provide and validate host patching, TLS certificates, secrets management, firewall/ingress, off-host encrypted backup storage, backup scheduling, monitoring/alerting, retention policy, disaster-recovery objectives, operator training and periodic production-environment restore drills.
