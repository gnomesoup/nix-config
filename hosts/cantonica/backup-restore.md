# Cantonica backup and restore

The managed jobs back up to Hoth at 04:00 and BorgBase at 05:00, local time, with
persistent timers and the shared jitter/retry policy. Each archive contains a
logical PostgreSQL dump whose full payload was read by `pg_restore`, a consistent
SQLite snapshot of Authelia, the Authelia
account file, photos, and the persistent Wardrowbe and Authelia secrets. The
PostgreSQL data directory, live SQLite files, Redis queues and sessions, and model
caches are not archived. Users sign in again after a restore. The database exports
and live photo traversal are not one atomic snapshot.

## First deployment

1. Activate Hoth first. Confirm `/mnt/backup2` is the expected mounted filesystem,
   and `borgbackup-repo-cantonica.service` succeeded. Use the wrapper for local
   repository access as it enforces the mount and ownership policy.
2. The Cantonica BorgBase key is `borgbase-client.pub` in this directory. Assign it
   to the Cantonica repository with **append-only** access. Hoth generates a
   separate key for monitoring and maintenance; assign only its public key full
   access to that same repository. It is at
   `/var/lib/managed-backups/identities/cantonica-borgbase-maintenance.pub` on Hoth.
3. Run `sudo backup-borg-cantonica-hoth info` and
   `sudo backup-borg-cantonica-borgbase info` on Hoth. **Only** for a confirmed
   new, empty destination, initialize it once on Hoth using the corresponding
   wrapper with `init --encryption=repokey-blake2`. Never initialize based on a
   failed `info` alone; check access and the repository's history first. Keep
   recovery access to the repository passphrases and export Borg keys offline.
4. Activate Cantonica and run `sudo systemctl start backup-cantonica-hoth.service`
   and `sudo systemctl start backup-cantonica-borgbase.service` separately. Check
   the journal, successful completion records, and completed archives on both
   destinations. On Hoth, run both `backup-monitor-cantonica-*` services to check
   remote freshness. Configure BorgBase missed-backup alerts. Cantonica's own
   email alerts need root-private `smtp-username` and `smtp-password` files in
   `/var/lib/managed-backups/notifications/`; this is independent of backup runs
   and Hoth-side alerting. Test email delivery separately with `sudo backup-health test`.
5. From each destination extract one precise completed archive into a private
   disposable directory. Check the PostgreSQL dump with `pg_restore --list`, then
   restore it into an isolated matching PostgreSQL instance. Read a known photo
   linked from the restored database. Validate the SQLite snapshot and the account
   and signing state in an isolated app instance. Do not overwrite live state.
   Leave automated maintenance disabled until restore acceptance.

The BorgBase URL and passphrases are encrypted in `secrets/` with SOPS. Borg receives
only an SSH alias; the actual endpoint is used in a private runtime SSH config.
Cantonica's
append-only private keys are encrypted separately for Cantonica only. For a lost
Cantonica host key, authorize new client keys; recover archives with Hoth's separate
credentials or the existing offline recovery material.
