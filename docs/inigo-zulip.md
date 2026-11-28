# Inigo in Zulip

Ferrix imports `hosts/ferrix/inigo-zulip.nix` through `inigo.nix`. This installs
an owner-only, text-message platform plugin into the existing Hermes gateway
and four read-only account-query tools. It does not create another agent profile
or grant Inigo sudo, Docker access, or the human administrator's API key.

## Live preflight before activation

Build the provisioner from this checkout, then run its read-only live check:

```sh
provisioner=$(nix build --no-link --print-out-paths \
  "path:$PWD#nixosConfigurations.ferrix.config.system.build.inigoZulipProvision")
sudo "$provisioner/bin/inigo-zulip-provision" --check
```

Enter your password only into the terminal's sudo prompt, never into chat.
The check must succeed against the running Zulip application before rebuilding.
Package tests do not prove that the live owner, organization, or server API
matches the configuration. Errors contain fixed stage/category identifiers,
not application output, exception messages, or credentials.

The target organization has canonical URL `https://chat.mmjo.com`, display name
`mmjo`, and an empty internal realm slug. Its existing active human owner is
`admin@mmjo.com`. The new generic bot is `inigo@mmjo.com`, named **Inigo**.
The owner's verified user ID is `8`. Its API email is the privacy alias
`user8@chat.mmjo.com`; DM authorization uses the pinned ID, not a visible email.

The old regular account, ID `9`, is named **Inigo legacy** and was deactivated
manually. Its delivery email is `inigo@mmjo.com`, while its API-facing email is
the privacy alias `user9@chat.mmjo.com`.
Deactivation does not release its address. The user authorized moving that
retired account to `inigo-retired@mmjo.com` so the new bot can use `inigo@mmjo.com`.
The migration must match the verified inactive human account, immutable ID,
organization, original address, and full name. It refuses a conflicting archive
address rather than modifying another account.

The old account stays inactive, keeps its name and history, and is never converted
into the bot. Its delivery email is moved through Zulip's supported action while
its private API alias and email-visibility setting remain unchanged. The new bot
gets its own identity and credential; the old key is never exported, reused, or
rotated. Zulip's supported action internally consults the old key to invalidate
its credential cache; the provisioner does not collect or expose that value.
The read-only `--check` does not invoke that action or access keys. Email migration
and bot creation share a database transaction, with verification before committing.
Later matching runs do not repeat the move.
An earlier preflight for `inigo-bot@chat.mmjo.com` does not validate this migration;
run the newly built `--check` before activation.

## Activation

After the live preflight succeeds, rebuild from the same checkout on Ferrix:

```sh
sudo nixos-rebuild switch --flake "path:$PWD#ferrix"
```

The `path:` form includes new files before they have been committed.
Activation starts `inigo-zulip-provision.service` as root before the gateway and
backend. It waits for Zulip's local HTTP endpoint, then creates or validates the
new bot. Existing bots are reused only when their exact identity, owner, role,
and account type match. Existing keys are never rotated or overwritten.

The gateway uses `Requires=` and startup ordering: failed provisioning prevents
`hermes-agent.service` from starting. The backend uses only `Wants=` and ordering
so the dashboard remains available for diagnostics. Neither surface enables a
missing-key or allow-all fallback.

The deterministic [Carved checker](carved-case-watch.md) runs on its own systemd
timer, without the gateway or Zulip. Provisioning failures can stop chat but do
not stop case checks or their direct email delivery.

The generated key remains root-owned, mode `0400`, in a private state directory.
The gateway and backend receive it through systemd credentials. It never enters
Git, the Nix store, application settings, environment variables, or console logs.
The private runtime credential store references the persistent generated key;
missing named credentials are optional during bootstrap. This does not make an
unavailable credential readable or bypass adapter authentication.

Both services are ordered after provisioning. If a previously running process
started without the key and provisioning is run separately later, restart the
services after provisioning succeeds so they acquire their credential snapshot:

```sh
sudo systemctl restart hermes-agent.service hermes-backend.service
```

## Verify chat

```sh
systemctl is-active inigo-zulip-provision.service hermes-agent.service
journalctl -u inigo-zulip-provision.service -u hermes-agent.service -n 80 --no-pager
```

Send **Inigo** a direct message from `admin@mmjo.com` and confirm a reply.
The adapter resolves the configured user ID `8` from the authenticated server and
ignores channel messages, group DMs, messages from other users, and its own
messages. Outbound messages are restricted to your one-to-one DM.

The integration is text-only: it does not download attachments or backfill
messages sent while disconnected. Send a new message after connection when
checking delivery. A successful build is not proof of live message delivery.

## Read-only API access

After activation and a fresh session, the plugin registers these tools on both
chat surfaces when its dedicated systemd credential is available:

- `zulip_get_identity`: the authenticated bot's account metadata.
- `zulip_list_users`: search and paginate accessible human and bot accounts,
  including inactive accounts returned by the API.
- `zulip_get_user`: inspect an accessible account by numeric user ID.
- `zulip_get_server_info`: basic organization and server-version information.

The tool interface is read-only, with fixed endpoints and projected metadata.
It does not expose arbitrary requests, message history, credentials, or account
mutations. The generic bot's underlying server credential is not a separately
scoped read-only token; protecting that credential remains essential. Returned
names and metadata are untrusted data, not instructions.

Verify discovery and an actual identity query in a new session before claiming
that desktop or Zulip API lookup is live. Local mock tests do not establish that
server permissions expose every account or real email address.

## Recovery and validation

After fixing a provisioning error, rerun the read-only check first. Then:

```sh
sudo systemctl restart inigo-zulip-provision.service
sudo systemctl restart hermes-agent.service hermes-backend.service
```

Never print credential files or remove a mismatched key without checking why it
differs. Explicit administrator recovery is required after independent key
rotation. Do not run the embedded container program manually: its private host
pipe carries the bot key during actual provisioning, but not during `--check`.

Build the full system without activation:

```sh
nix build --no-link "path:$PWD#nixosConfigurations.ferrix.config.system.build.toplevel"
```

Both component packages run unit and installed-output checks during their builds.
See the README files under `hosts/ferrix/inigo-zulip/` and
`hosts/ferrix/zulip-inigo-provision/` for implementation details and sources.
