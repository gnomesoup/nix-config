# Inigo Zulip provisioning (Ferrix)

`package.nix` exposes `inigo-zulip-provision`. Run it **as root**, without
arguments, either from a root oneshot unit or from an administrator's shell.
`--help` is read-only; unrecognized arguments are rejected. The command does
not restart services, activate Nix configurations, or request a password.

Run the administrator-only preflight first:

```console
sudo /run/current-system/sw/bin/inigo-zulip-provision --check
```

`--check` verifies the pinned runtime version, imports, call signatures, model
field metadata, exact realm/owner/requested bot address, and any matching bot's
identity.
If the bot is absent, it checks the display name and Zulip's official creation
permissions. It does not invoke actions, take database row locks, access API-key
values (including deferred ORM credential columns), or touch local credential
state. It predicts the exact ID9 email migration and checks the archive address
against both email fields, including inactive users. A successful check is not
a reservation or a live creation test.

## Fixed identity and behavior

- Organization: root realm `string_id=""`, URL `https://chat.mmjo.com`.
  `mmjo` is its display name, not the database lookup key.
- Existing active human owner: immutable **ID8**, delivery address
  `admin@mmjo.com`, in that organization. An account merely acquiring that
  address is not accepted. Its API-visible email is privacy-masked
  (`user8@chat.mmjo.com`); delivery email is the address checked here.
- Full name `Inigo`, generic bot type `1`, member role `400`.
- Exact administrator-requested bot address: **`inigo@mmjo.com`**. The root
  management action accepts this explicit email. The public bot-creation view's
  `-bot` suffix and `realm.get_bot_domain()` naming convention is not imposed.
- Existing accounts are reused only when their bot identity, owner, active
  status, generic type, member role, and absence of special administrative
  flags all match. No existing bot is renamed, reassigned, reactivated,
  promoted, or converted into a bot. Existing bot settings are preserved.
- The administrator explicitly authorized moving the already-inactive human
  **ID9** to **`inigo-retired@mmjo.com`**, freeing the requested bot address.
  Only its delivery email may change; its API pseudonym, name, visibility,
  inactive status, roles, history, password, and key are preserved. Any active account
  blocking a new bot's display name fails with `stage=name`,
  `category=name_conflict`; no account is automatically retired. Reusing an
  exact existing bot does not run creation-only name/permission checks.
- Missing bots are created with `do_create_user` and `notify_created_bot`, after
  Zulip's name and owner-permission checks. No password is set. Creation uses
  Zulip's normal action/audit/event machinery, not raw ORM inserts.
- Existing API keys are only read, never regenerated. A mismatch against an
  already-persisted credential is an error, not permission to overwrite it.

## Narrow server-root migration

The host entry point requires effective UID 0. Its only email-change operation
is the fixed ID9/address migration; it exposes no general email-mutation input.
It requires the exact root realm, verified full name `Inigo legacy`, human type
(`is_bot=false`, `bot_type=null`), inactive status, API email exactly
`user9@chat.mmjo.com`, and delivery email exactly `inigo@mmjo.com` (or the archive
address on rerun). A different ID/name/type/active state/pseudonym/delivery address
fails closed. The realm's numeric ID is resolved from its empty slug and exact
URL, not hardcoded; the observed ID2 is represented in the tests.

The observed legacy email visibility is `3`, so Zulip's supported action changes
only `delivery_email`; `email` remains the privacy pseudonym. The script never
changes visibility or makes the human's email public. If visibility becomes
public before a required migration, preflight refuses because the action would
overwrite the pseudonym. Post-action verification requires all projected legacy
identity, privilege, and privacy fields to remain unchanged except delivery
email. A fresh bot still has public `email` and `delivery_email` both exactly
`inigo@mmjo.com`; it never reuses the human's identity or key.

`do_change_user_delivery_email(..., acting_user=None)` records this as a
server-level action, not as an owner REST request. The normal REST endpoint
requires both an administrator role and `can_change_user_emails`; those flags
are neither granted nor required for this explicitly authorized root operation.
Bot creation still uses `acting_user=owner` and Zulip's official bot-creation
permission checks. The bot always remains an ordinary member without special
administrative flags.

Both fields of `inigo-retired@mmjo.com` must be free of other accounts, even
inactive accounts and case variants. An already-archived ID9 is validated but
never rewritten; absent-bot retries and matching-bot reruns are safe. Other
identities occupying the target address are not moved. The email action,
post-action verification that neither unique field still holds the target address,
and bot creation share one outer database transaction. Creation failure rolls
back the email move. Zulip's supported action handles cache invalidation and
audit records; its normal on-commit event callbacks are preserved, not reimplemented.

**Upstream credential-read caveat:** Zulip 11.6's email action calls
`delete_user_profile_caches`, which internally reads the old `api_key` solely
to invalidate its cache entry. The provisioner never reads or returns that
value itself, and the action does not rotate it. Therefore an absolute ban on
even upstream internal key access is incompatible with this supported action.
`--check` does not invoke it and remains entirely API-key-free. Do not bypass
cache invalidation to avoid that internal access.

The command uses the deployment's exact Compose project/file/service:
`docker compose --project-name zulip -f /etc/zulip/compose.yaml exec -T
--user root zulip su zulip -c ...`. The management shell runs as **zulip**, not
root, at `/home/zulip/deployments/current/manage.py`. Program source is sent on
stdin; no credentials are put in command-line arguments or Nix expressions.
The container code refuses unreviewed versions other than Zulip **11.6**.

## Credential boundary

The container emits a private JSON response to the host's captured pipe.
Neither that response nor the captured application stdout/stderr is forwarded
to the terminal or journal. Host stdout contains only fixed-identity public
JSON metadata: status (`created`/`existing`), realm, site, bot email, owner email,
and bot user ID. Check output adds `stage=complete`, `bot_status=absent|existing`,
`name_status=available|existing`, `migration_status=required|already_archived`,
`legacy_user_id=9`, and `archive_email=inigo-retired@mmjo.com`, but no key.
`required` is accepted only when the bot is absent. Failures produce only
allowlisted `status`, `stage`, and `category` fields and a nonzero exit status.
Arbitrary upstream exception text and captured output are suppressed. Do not
run the container program manually to inspect its output.

The host atomically publishes `/var/lib/inigo-zulip/api-key`, root-owned with
mode `0400`, inside a root-owned `0700` directory. Publication uses a flushed,
fsynced private temporary file and a no-clobber hard link; matching reruns leave
the credential inode untouched. A private filesystem lock prevents concurrent
host runs, and a database realm-row lock serializes the application operation.
Symlinks, multiply-linked files, nonregular files, incorrect ownership/modes,
and malformed local credentials are refused before invoking Docker.

Keep this directory outside the Nix store and source tree. A root unit may use
`StateDirectory=inigo-zulip` and `StateDirectoryMode=0700`, then the assistant
service can consume the existing file through systemd `LoadCredential`. No SOPS
migration is required to use this design. Never add this plaintext key to Git,
Nix string values, environment variables, command arguments, or console logs.

A database commit and a host filesystem publication cannot be one transaction.
If creation succeeds but the process fails before publishing the file, the next
run safely retrieves the same bot/key. If an administrator independently rotates
the bot key, a stale local credential is intentionally preserved and provisioning
fails; reconcile the designated credential explicitly as an administrator rather
than teaching this command to rotate or overwrite it. A crash during publication
can leave a private `.api-key-*` temporary file; multiple links on the destination
are deliberately fail-closed and require administrator inspection.

## Nix integration and startup

Instantiate with `pkgs.callPackage ./zulip-inigo-provision/package.nix { }` from
`hosts/ferrix`. The root unit's `ExecStart` should run that package's
`bin/inigo-zulip-provision` before the assistant starts. It needs the root Docker
socket, the running Compose deployment, and write access to its state directory.
Do not grant the assistant user Docker or sudo access.

`After=zulip.service` alone does not guarantee application/database readiness:
`zulip.service` uses Compose `up -d`. Arrange bounded unit retries or explicit
readiness handling in the calling unit. This script makes one bounded Docker
attempt (180-second timeout), fails closed on startup errors, and never restarts
anything itself. Do not skip provisioning merely because the key file exists;
reruns also verify the current application identity/key.

## Verification and limits

```console
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover \
  -s hosts/ferrix/zulip-inigo-provision -v
```

The derivation runs the tests in both `checkPhase` and `installCheckPhase` and
executes the installed CLI as an actual unprivileged user. Tests use real local
files, permissions, symlinks, FIFOs, hard links, and advisory locks, plus a fake
ORM/runtime executing the embedded program without Docker. Fixtures contain dummy
keys, not live credentials. The embedded Zulip program is syntax-checked, and its
calls were checked against the pinned upstream source. These are not live
Zulip/database integration tests. Live owner existence, creation, event delivery,
and root credential ownership still require an administrator-run invocation.

## Primary references reviewed

- Zulip 11.6 management-shell guidance (use action functions for cache, event,
  and audit correctness):
  https://github.com/zulip/zulip/blob/11.6/docs/production/management-commands.md
- Exact creation view: `add_bot_backend`, including `short_name + '-bot'`,
  `realm.get_bot_domain()`, permission checks, `do_create_user`, and
  `notify_created_bot`:
  https://github.com/zulip/zulip/blob/11.6/zerver/views/users.py
- Exact action signatures and bot notification:
  https://github.com/zulip/zulip/blob/11.6/zerver/actions/create_user.py
- Supported email action, server-level audit actor, and cache invalidation:
  https://github.com/zulip/zulip/blob/11.6/zerver/actions/user_settings.py
  https://github.com/zulip/zulip/blob/11.6/zerver/lib/cache.py
- Owner permission and bot-name checks:
  https://github.com/zulip/zulip/blob/11.6/zerver/lib/users.py
- Bot domain derivation (valid realm host first), realm URL, user fields and
  numeric constants:
  https://github.com/zulip/zulip/blob/11.6/zerver/models/realms.py
  https://github.com/zulip/zulip/blob/11.6/zerver/models/users.py
  In 11.6, `UserProfile.api_key` is a concrete `CharField`, not a separate
  `UserAPIKey` model. Metadata inspection checks its presence without reading
  it; the explicit `.only(...)` projection excludes it and `password`. Normal
  provisioning accesses the deferred `bot.api_key` only after identity checks.
- Existing `create_user` management command has no generic-bot provisioning
  interface; it is not used:
  https://github.com/zulip/zulip/blob/11.6/zerver/management/commands/create_user.py
- Exact image source/version and `su zulip -c` deployment path:
  https://github.com/zulip/docker-zulip/blob/ghcr-11.6-1/Dockerfile
  https://github.com/zulip/docker-zulip/blob/ghcr-11.6-1/entrypoint.sh
- Generic bots have normal user-like access, unlike incoming-webhook bots:
  https://zulip.com/help/bots-overview

The creation view is an internal server API; do not assume a stable public
`add-bot` REST endpoint. Re-review these internal functions when upgrading Zulip.
