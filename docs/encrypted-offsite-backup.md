# Encrypted off-site backup and recovery design

## Objective and boundaries

Keep an encrypted, independently administered copy of the coordinated PostgreSQL plus attachment backup outside the production host and its failure domain. The local backup workflow remains responsible for producing one consistent batch; the local verifier checks the manifest, SHA-256 digests and archive structure. The off-site layer uses Restic, which encrypts repository contents before upload.

This is a template, not a configured cloud account. No cloud credentials, repository password, access key, bucket name, private key or customer data is committed here. The organization must select an approved provider, region, retention schedule, legal/data-residency requirements and key custodian.

## Separation of duties and storage

- Primary backup: restricted local directory on a separate volume from PostgreSQL data.
- Off-site copy: separate account/project and preferably separate region/provider or independently administered storage.
- Repository encryption: Restic repository encryption with a high-entropy password stored only in an approved secrets manager; provide it to the job through a root-readable password file or systemd credential.
- Provider authentication: prefer workload identity/instance role or a dedicated short-lived identity. Do not store static cloud access keys in this repository, application environment files, command-line arguments or shell history.
- Access: separate backup writer from restore reader/administrator where supported; enable provider-side versioning/object lock/immutability only after validating retention and recovery implications.
- Network: TLS to the storage provider, egress allowlist, no inbound public access to the LIMS host.
- Monitoring: alert on missing scheduled runs, failed uploads, repository growth, credential expiry, storage quota and failed restore drills.

## Template configuration

Copy ops/restic/backup.env.example to a host-only configuration file such as /etc/lims/restic-backup.env; restrict it to root (chmod 600). Replace all placeholders outside Git. Configure provider credentials separately through the host identity or secrets manager.

RESTIC_PASSWORD_FILE must reference a root-only secret file created by the organization's secrets-management process. Do not put the password value in the environment file. RESTIC_REPOSITORY must point to the organization's approved remote repository.

Initialize a new Restic repository only as a separately approved one-time administrative action after verifying the target account, bucket/path, encryption password custody and recovery access. The upload script intentionally refuses to initialize a repository or change retention automatically.

## Backup execution

1. Run the coordinated local backup:
~~~bash
sudo bash scripts/backup-lims.sh
~~~
2. Verify the exact manifest:
~~~bash
sudo bash scripts/verify-lims-backup.sh /srv/lims-backups/lims-backup-<UTC timestamp>.manifest
~~~
3. Load the root-only Restic configuration and provider identity through the host's approved mechanism, then upload:
~~~bash
sudo bash scripts/backup-lims-offsite-restic.sh /srv/lims-backups/lims-backup-<UTC timestamp>.manifest
~~~
4. Record the Restic snapshot ID, timestamp, repository identifier (not its password), local manifest digest and operator in the backup register.
5. Confirm a separate monitoring process observes the successful snapshot and alerts if the expected daily snapshot is absent.

The script verifies the local manifest and payloads before upload, checks that the remote repository already exists, and uploads the manifest plus its exact database and attachment archives. It does not print the encryption password, initialize repositories, prune snapshots or silently delete older copies.

## Retention and immutability

The quality manager, IT owner and records owner must approve retention periods for raw test exports, reports, audit records and backup media. Set Restic retention (forget/prune) only after:
- the required retention schedule and legal holds are documented;
- a second independent copy exists;
- a representative restore has passed;
- retention settings have been reviewed by a second administrator;
- the repository's immutable-storage behavior and deletion protection have been tested.

Do not blindly run restic forget --prune; it can permanently remove recovery points. Record every retention change and retain a recovery path for the repository password.

## Isolated restore drill

1. Provision a disposable host or isolated volume that cannot reach production database services.
2. Obtain the Restic password and provider read access through the approved recovery process.
3. List snapshots and restore the chosen snapshot to an empty temporary directory:
~~~bash
restic snapshots --tag lims
restic restore <snapshot-id> --target /srv/lims-restore-drill
~~~
4. Run the local verifier against the restored manifest.
5. Restore PostgreSQL into a new isolated database and attachments into a new isolated Docker volume using the approved recovery runbook. Never point the drill at the production database or production attachment volume.
6. Compare Alembic revision, key record counts, attachment SHA-256 digests, sample/report relationships, representative raw XLS/XLSX/CSV files and report PDFs.
7. Record actual start/end times, recovery point, recovery duration, exceptions, evidence links, operator and independent reviewer. Open a corrective action for any discrepancy.

A successful upload, Restic snapshot listing or archive checksum does not prove application recovery. Conduct and sign a full restore drill at the interval approved by laboratory management.

## Operational failure handling

- If local verification fails, do not upload; preserve the failed evidence and investigate the local backup.
- If the remote upload fails, retain the verified local batch, alert the backup owner and retry under controlled operation.
- If repository credentials are suspected compromised, revoke/rotate provider credentials and assess whether the Restic password or repository contents were exposed.
- If the Restic password is lost, encrypted repository contents are unrecoverable. Maintain a tested, access-controlled recovery escrow with at least two authorized custodians.
- If ransomware or host compromise is suspected, isolate the source host and use a separately administered recovery identity and clean restore environment.

## Approval record (complete only after actual review)

| Role | Name / signature | Date | Decision / conditions |
|---|---|---|---|
| IT / infrastructure owner | ____________________ | __________ | ____________________ |
| Laboratory quality manager | ____________________ | __________ | ____________________ |
| Information security owner | ____________________ | __________ | ____________________ |
| Records / data owner | ____________________ | __________ | ____________________ |
