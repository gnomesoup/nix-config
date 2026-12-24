# Cantonica Wardrowbe password authentication

`wardrowbe-auth.nix` supplies the local password gateway. The host imports and
enables **both** `cantonica.wardrowbe.enable` and `cantonica.wardrowbe.auth.enable`;
neither is enabled by this module alone.

## Interface and first password

- Public URL: `https://wardrobe.mmjo.com/`, through Kamino's Traefik. Local URL:
  `https://cantonica.tailbb897.ts.net/`; password UI at `/authelia/` on each.
  Cantonica maps only the Tailscale hostname to `127.0.0.1` for offline use.
  Other Tailnet clients retain their normal Tailscale DNS view.
- Nginx listens on IPv4/IPv6 443, but only `tailscale0` gets a firewall port rule.
  No global/LAN port is opened. Evaluation rejects a globally opened TCP443/range.
- Local frontend/API are the core's loopback `18080`/`18081`; this module adds a
  public frontend on loopback `18082`, using the same pinned image and secrets.
  All app routes, including
  `/api/v1/auth/sync` and `/api/auth/*`, require the Authelia session. Client identity
  headers are replaced, not trusted. Application Bearer headers remain intact;
  the authorization subrequest uses CookieSession only.
- Native instance/user/group: `authelia-wardrowbe`. No fixed UID is allocated, so
  core UID/GID984 remain exclusively `wardrowbe`.
- Bootstrap creates an empty user database on a fresh install and leaves existing
  accounts untouched. There is no default account, email, or password.
  Authelia stays stopped until the first account is created; `--add` starts it.
- Create each account explicitly on Cantonica:

  ```sh
  sudo wardrowbe-password --add USERNAME --email EMAIL
  ```

  Usernames are lowercase ASCII identifiers, at most 32 characters, starting with
  a letter; digits, `_` and `-` are allowed. The address is required. Existing
  usernames and case-insensitive email collisions are rejected without a write.
  The password is entered twice at a real terminal, without echo, and must be at
  least 12 characters. Passwords are never accepted as command-line arguments.
- Reset a password with `sudo wardrowbe-password USERNAME`; correct an existing
  account's address with `sudo wardrowbe-password --set-email USERNAME --email EMAIL`.
  The latter preserves the username and password. Before first native sign-in,
  sign out and back in through the browser and verify the address and existing closet.
  Changes are locked and atomic, and Authelia watches the database for updates.

## Native iOS sign-in

- The app's server URL is `https://wardrobe-api.mmjo.com`. Kamino must route this
  hostname to Cantonica's existing HTTPS upstream, preserving the HTTP Host and
  verifying the Tailnet certificate with the existing upstream SNI. Only
  `/api/v1/` is served there; do not attach browser ForwardAuth to this router.
  Omit callback query strings from ingress access logs.
- `https://wardrobe.mmjo.com/authelia` is the issuer. The `wardrowbe-ios` public
  client requires Authorization Code with S256 PKCE and uses the exact callback
  `https://wardrobe-api.mmjo.com/api/v1/auth/mobile-callback`. The keys are
  generated on Cantonica and held outside the Nix store. Existing browser and
  offline kiosk login remain on their original hosts.
- After deploying, verify discovery, mobile `/api/v1/auth/config`, rejection of
  an unauthenticated protected API request, and fresh browser login. Confirm the
  browser shows the expected email and existing closet before native sign-in.

## Remember Me

Browser logins with Remember Me selected last 185 days at the Authelia layer.
Unchecked logins retain the normal idle and expiration limits. Sessions live in a
dedicated, disk-backed Redis instance reachable only over a Unix socket shared
with the Authelia group. Switching from in-memory sessions requires signing in
again once. Verify the kiosk still opens the closet without a password prompt
after the shorter Wardrowbe API token expires; the gateway test does not exercise
the frontend's automatic re-sign-in.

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
- Each frontend has its own absolute NextAuth URL and Authelia logout URL. The
  corresponding Nginx vhost sends only its fixed hostname upstream, including
  the authorization subrequest's original URL. Both use the same local accounts
  and backend; passwords, identity metadata and secret files remain unchanged.
  `/authelia/logout` is a browser SPA; its JS calls the logout API. Cookie domains
  and sessions are separate: signing out on one hostname does not sign out the
  other. Browser-local drafts and upload queues are likewise origin-specific.

## Public reverse proxy boundary

Kamino terminates public TLS and connects to
`https://cantonica.tailbb897.ts.net:443`, preserving HTTP Host
`wardrobe.mmjo.com`. The two Cantonica vhosts use the same cached Tailscale
certificate: TLS SNI authenticates the upstream, while HTTP Host selects the
public frontend, cookie domain and redirect origin. Keep upstream certificate
verification enabled; do not expose ports `18080`, `18081`, or `18082`.

Only Kamino's Tailscale addresses `100.78.62.127` and
`fd7a:115c:a1e0::4d01:3e83` may supply `X-Forwarded-For`. Nginx uses the last
forwarded address from that trusted peer and replaces forwarding headers before
passing requests to Authelia or the application. Other peers cannot forge the
effective client IP. Recheck these addresses if Kamino is re-enrolled.

The local frontend, loopback DNS mapping, certificate cache and kiosk target are
unchanged. Public DNS, Kamino, and public certificate issuance are not local boot
or login dependencies. The second frontend adds a 256 MiB memory ceiling, not
a second backend, database, photo store or worker pool. Backend notification
links use the public URL; ordinary API/image requests stay same-origin.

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

`test_gateway.py` runs real Nginx and Authelia with synthetic users, credentials
and TLS, plus recording frontend/API stubs. It tests both hosts' password login,
cookie domains, authorization redirects, logout revocation, identity replacement,
Bearer preservation, frontend selection, and trusted/untrusted client-IP headers.
Its certificate covers only the Tailscale hostname; TLS validates that name while
HTTP Host selects the public site, matching Traefik's upstream connection.

The integrated `cantonica-base` build supplies the fixture and pinned binaries:

```sh
nix build path:$PWD#checks.x86_64-linux.cantonica-base --no-link
```

A standalone Python test run skips gateway tests unless
`WARDROWBE_GATEWAY_FIXTURE` names the evaluated JSON fixture and Nginx/Authelia
are on PATH. These are gateway tests, not a full Wardrowbe stack or browser:
deployment still needs actual application login/logout, user sync, upload/browse,
and a disconnected reboot acceptance test. Local logout must never redirect to
the public hostname, and public logout must never redirect to the Tailnet name.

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
