# Encrypted off-site backup configuration wrapper

The repository includes `scripts/run-lims-offsite-restic.sh` to load a host-only Restic configuration safely before invoking the verified upload script.

1. Copy `ops/restic/backup.env.example` to `/etc/lims/restic-backup.env`.
2. Edit the copy on the backup host, replacing every placeholder. This file is sourced as shell input, so only trusted administrators may edit it.
3. Set ownership and permissions:
~~~bash
sudo chown root:root /etc/lims/restic-backup.env
sudo chmod 600 /etc/lims/restic-backup.env
sudo install -d -o root -g root -m 0700 /etc/lims/secrets
~~~
4. Provision the Restic password through the approved secret manager. Store it at the configured path with root ownership and mode 0600. Do not paste it into this repository, the example file, shell history or a ticket.
5. Provision provider access using an approved workload identity / instance role or a root-only provider configuration. Do not add static access keys to this file.
6. Initialize the remote repository only as a separately approved one-time action, after verifying the account, region, repository path and password escrow.
7. Upload a verified manifest:
~~~bash
sudo bash scripts/run-lims-offsite-restic.sh /srv/lims-backups/lims-backup-<UTC timestamp>.manifest
~~~

The wrapper rejects symlinks, non-root-owned config, group/other-readable config and password files. It never prints the configured repository password. It intentionally does not initialize, prune or forget remote snapshots. The organization must still test the provider identity and perform an isolated restore drill.
