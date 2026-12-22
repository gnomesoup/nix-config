# Cantonica Wardrowbe password authentication

`wardrowbe-auth.nix` supplies the local password gateway. The host imports and
enables **both** `cantonica.wardrowbe.enable` and `cantonica.wardrowbe.auth.enable`;
neither is enabled by this module alone.

## Interface and first password

- Canonical URL: `https://cantonica.tailbb897.ts.net/`; password UI at `/authelia/`.
  Cantonica maps that hostname to `127.0.0.1` for offline use. Other Tailnet clients
  retain their normal Tailscale DNS view.
- Nginx listens on IPv4/IPv6 443, but only `tailscale0` gets a firewall port rule.
  No global/LAN port is opened. Evaluation rejects a globally opened TCP443/range.
- Frontend/API are the core's loopback `18080`/`18081`. All app routes, including
  `/api/v1/auth/sync` and `/api/auth/*`, require the Authelia session. Client identity
  headers are replaced, not trusted. Application Bearer headers remain intact;
  the authorization subrequest uses CookieSession only.
- Native instance/user/group: `authelia-wardrowbe`. No fixed UID is allocated, so
  core UID/GID984 remain exclusively `wardrowbe`.
- Initial user `angela`, display name **Angela**, technical email
  `angela@cantonica.home.arpa`. No real person's email is inferred. Only Angela is
  initialized; the database accepts multiple users and preserves their identities.
- Bootstrap initializes an Argon2id hash of a random discarded password. There is
  **no usable default password**. This permits the login UI to start before the
  user configures their actual password; it does not enable automatic/dev login.
- Set it **locally at a real terminal**, after service bootstrap:

  ```sh
  sudo wardrowbe-password
  ```

  Two `getpass` prompts; minimum12 characters. No password arguments, stdin pipes,
  output, environment variable, shell history, or agent chat. Uses argon2-cffi's
  standard `PasswordHasher` Argon2id defaults, not a custom password algorithm.
  The database update is locked/atomic and Authelia watches it for changes.

- To add a future user, run `sudo wardrowbe-password --add USERNAME`; to reset an
  existing user's password, run `sudo wardrowbe-password USERNAME`. With no
  username, the command targets Angela. Usernames are lowercase ASCII identifiers,
  at most 32 characters, starting with a letter; digits, `_` and `-` are allowed.
  The display name is derived from the username and the technical email is
  `USERNAME@cantonica.home.arpa`. Creation is explicit: it refuses an existing
  username or colliding email without changing the database. Password reset never
  creates an unknown user. All other accounts and password hashes are preserved.
  These are local runtime operations, not Nix rebuilds. Wardrowbe synchronizes
  separate identities from the authenticated username/email on login; live
  multi-account application acceptance remains a deployment check.

## Persistent credentials and ordering

- Core state `/var/lib/wardrowbe/secrets/state.json` remains authoritative. The
  header generator reads `forward_auth_secret` unchanged and validates its existing
  64-lowercase-hex format. No replacement secret is generated for Wardrowbe.
- `wardrowbe-secrets` precedes `wardrowbe-auth-header`; Nginx requires the latter.
  The root0600 include is `/run/wardrowbe-nginx/forward-header.conf`; Nginx receives
  it via systemd `LoadCredential`, not a world-readable store file.
- Authelia JWT/storage/session secrets are root0600 under `/var/lib/wardrowbe/auth`.
  The native module delivers them with `LoadCredential` and `_FILE` variables.
- User DB `/var/lib/authelia-wardrowbe/users.yml` is0600, owned by the auth user,
  under its0700 state directory. SQLite and filesystem notifier remain local.
- Bootstrap preserves the password, all existing secrets and user metadata. Partial,
  corrupt, symlinked or hardlinked state fails closed rather than silently rotating.
  Missing initialized user data or lost secrets with an existing user database also
  fails closed. Back up Authelia state/secrets alongside the core database/photos.
- Authelia requires `wardrowbe-auth-bootstrap`. Its inherited network-online gate is
  removed; file auth/filesystem notifier and disabled NTP startup probe require no
  network. Off-host AI is **not** an authentication/proxy dependency.
- Frontend logout URL is merged into the core definition here, without editing the
  core module. `/authelia/logout` is a browser SPA; its JS calls the logout API.

## TLS cache, offline boots and renewal

Authoritative root0600 certificate/key:
`/var/lib/wardrowbe/tls/{cert.pem,key.pem}`. The parent reports an existing real
certificate expiring March22,2027; this code never opens that deployed key during
local tests.

`wardrowbe-tls-bootstrap` validates cached certificate dates, exact SAN hostname
and certificate/private-key correspondence. A valid cached pair is used **without
calling `tailscale cert`**. Missing/unusable TLS triggers a bounded initial issuance;
if it cannot obtain a valid pair it fails closed rather than serving plain HTTP.

Root's0700 cache is not traversable by Nginx. The helper publishes0400 files owned
by nginx in root:nginx0750 `/run/wardrowbe-tls`. Nginx points there. TLS deliberately
uses these private runtime copies instead of `LoadCredential`, whose snapshot
would not refresh on a normal reload.

The independent renewal timer runs daily and after boot, with randomized delay.
It invokes `tailscale cert` into a private staging directory, validates both new
files before replacement and preserves usable cached TLS on failure. Only after
successful publication does it request `systemctl --no-block reload nginx.service`
**if already active**. It never starts Nginx, never runs reload from Nginx's own
bootstrap dependency, and has no reverse requirement on Nginx. This avoids the
startup/reload dependency deadlock.

Tailscale issuance/renewal needs connectivity. A valid cached public certificate
supports disconnected boots, **not indefinite use after its expiry**. Keep the
system clock correct. Tailnet remote access itself still needs a working network.

## Local checks

Use the pinned Python environment containing `argon2-cffi` and `cryptography`:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover \
  -s hosts/cantonica/wardrowbe/auth -p 'test_*.py' -v
nix eval --impure --json --expr \
  'import ./hosts/cantonica/wardrowbe/auth/check.nix {}'
nix eval --impure --json --file hosts/cantonica/wardrowbe/auth/full-host.nix
nixfmt --check hosts/cantonica/wardrowbe-auth.nix \
  hosts/cantonica/wardrowbe/auth/{check,full-host}.nix
```

The system Python may lack these packages. Obtain the Python interpreter from the
module's evaluated helper ExecStart or use the repository's pinned nixpkgs
`python3.withPackages (ps: [ ps.argon2-cffi ps.cryptography ])`.

`check.nix` evaluates enabled and disabled modules and boundary/dependency/firewall
invariants. `full-host.nix` extends the real flake host through `extendModules`
without modifying parent-owned files; uses `path:` so untracked new files count.
Tests use synthetic credentials/certificates and temporary directories only.
They exercise real Argon2id, real TTY password entry/no echo, permissions,
idempotence, corrupt/lost state, link rejection, cache-first TLS, renewal failure,
and certificate/key mismatch. Fetch/reload boundaries are inert local callbacks.

The integrated `cantonica-base` check runs the auth/core fixtures alongside host
policy assertions. Account tests cover Angela-only initialization, explicit
creation, account collision rejection and password reset without changing other
users. Packaged helper validation and generated-Nginx syntax checks are separate
from activation; none establishes current-module live proxy acceptance.

The earlier research prototype separately passed18 live Authelia/Nginx proxy
checks using generated NixOS configuration and a recording upstream, not the full
Wardrowbe stack. Deployment still needs actual browser login/logout, user sync,
upload/browse/edit, and a disconnected reboot acceptance test.

## Primary sources

- Wardrowbe ForwardAuth contract (pinned researched application commit):
  https://github.com/Anyesh/wardrowbe/blob/2748bb3432e48a990ff40e677dc14d256cc319a9/docs/forward-auth.md
- Authelia subpath/configuration and Nginx integration, matching tested4.39.28:
  https://github.com/authelia/authelia/blob/v4.39.28/config.template.yml
  https://github.com/authelia/authelia/blob/v4.39.28/docs/content/integration/proxies/nginx.md
- Tailscale certificate issuance/renewal:
  https://tailscale.com/kb/1153/enabling-https
- Nix option authority: this flake's pinned
  `nixos/modules/services/security/authelia.nix` and
  `nixos/modules/services/web-servers/nginx/default.nix`.
