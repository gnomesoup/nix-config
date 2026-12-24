# Wardrowbe core integration

This module is intentionally **not imported or enabled** by this change. The parent
integration must import `hosts/cantonica/wardrowbe-core.nix` and set
`cantonica.wardrowbe.enable = true` together with the password-authenticating proxy
and TLS. No dev login, local inference, proxy, kiosk, or firewall changes are here.

## Interface

- Rootful Podman with a dedicated `wardrowbe` bridge. This is not an `--internal`
  network because the workers need outbound access to remote AI. No DB/Redis ports
  are published. The API/frontend publish only `127.0.0.1:18081`/`:18080`.
- The exact six OCI names are `wardrowbe-{postgres,redis,backend,frontend,worker,image-worker}`.
  The generated systemd units are prefixed `podman-`.
- Private persistent bind mounts are `/var/lib/wardrowbe/{postgres,redis,uploads,rembg-models}`.
  Uploads/model-cache owner is the dedicated `wardrowbe` UID/GID **984**. Confirm
  this ID is unused in the final host composition. Backend entrypoints receive
  PUID/PGID=984; they run initially as root to remap appuser/chown and then drop
  privileges using upstream gosu. Frontend retains upstream default nextjs UID.
- `wardrowbe-secrets.service` is a root oneshot. Its authoritative state is
  `/var/lib/wardrowbe/secrets/state.json`, with `postgres_password`, `secret_key`,
  `nextauth_secret`, `forward_auth_secret`. The directory is 0700 and state/env
  files are 0600. There are no secret values in Nix expressions or the store.
  Writes are locked, atomic and fsynced; invalid/missing persisted state is not
  silently rotated. Missing generated env files are rebuilt from valid state.
- The parent's root-only proxy-header generator should require/after
  `wardrowbe-secrets.service`, read **only** `forward_auth_secret`, and write its
  protected fragment below `/run/wardrowbe-nginx`. It must overwrite/remove
  untrusted incoming identity/auth headers, inject authenticated identity, and
  prevent unauthenticated access to both upstream ports. This core does not
  supply the password database, Authelia, proxy identity or logout route.
- Backend notification links use `https://wardrobe.mmjo.com`; CORS allows that
  exact origin and `https://cantonica.tailbb897.ts.net`. The core frontend keeps
  the latter as its NextAuth URL for offline operation. The auth module adds a
  second frontend for the public origin, sharing the existing backend and data.
  Frontend `BACKEND_URL` is `http://wardrowbe-backend:8000`; `/api/auth/*` must
  reach frontend. The backend receives `TRUSTED_PROXY_COUNT=1`, assuming exactly
  one host Nginx replaces X-Forwarded-For with the validated client address.
  Traefik's extra hop is normalized there, not trusted directly by the backend.
- `wardrowbe-migrate.service` requires running DB/Redis units, checks PostgreSQL
  **TCP** readiness (not the temporary init socket) and Redis PONG, then runs
  `alembic upgrade head` in the pinned backend image. API/both workers require
  this oneshot to succeed before starting. Frontend requires API startup.
- Migration image/settings changes retrigger the oneshot. Take a DB+photo backup
  before upgrades; this module does not implement backups or migration rollback.
  Back up credential state together with the database; loss of the complete
  secrets directory with an initialized PostgreSQL database fails closed.

## Offline and memory constraints

Images are immutable digest pins with `pull = "missing"` (also on the migration
container). The root Podman image store must contain **all four exact pins**
before an offline boot. No registry-login service or network-online dependency
is added to this stack. Missing images legitimately need registry access. The
application itself may perform best-effort remote AI health calls; this is not a
systemd startup gate and AI success is not migration readiness.

Container memory limits are 256m PostgreSQL, 128m Redis, 384m API, 256m frontend,
384m tagging worker, 1280m image worker, with CPU and PID caps and container swap
capped at the same memory value. Migration is capped at 512m before the app
starts. These are conservative ceilings, **not measured working-set guarantees**.
The image worker loads the smaller `u2netp` rembg model from a read-only,
hash-pinned Nix store file, so the first job does not need internet access.
Background removal remains single-job and local. Verify on the Surface with
a representative garment and check worker restarts and mask quality; local
memory probes do not verify the deployed container. Image decode is capped at
12 megapixels and uploads at 20 MB; proxy body
limits should match. Queue Redis uses AOF/everysec and noeviction; it is not a
backup or a guarantee against all job loss.

## Source verification

Application image/settings/commands match upstream commit
`2748bb3432e48a990ff40e677dc14d256cc319a9`:
`docker-compose.prod.yml`, `backend/docker-entrypoint.sh`,
`backend/app/config.py`, `backend/app/workers/worker.py`,
`backend/app/workers/image_worker.py`, and `frontend/Dockerfile`.
The local immutable research clone was used read-only. Four supplied digest
formats are checked during isolated evaluation; no registry probe or live
container test is claimed here. The shared backend env carries the same
forward-auth secret to API and both workers; frontend has the matching secret.

## Local verification (no deployment)

Run from the repository root:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover \
  -s hosts/cantonica/wardrowbe/core -p 'test_*.py' -v
nix eval --impure --json --expr \
  'import ./hosts/cantonica/wardrowbe/core/check.nix {}'
nixfmt --check hosts/cantonica/wardrowbe-core.nix \
  hosts/cantonica/wardrowbe/core/check.nix
```

Tests generate only synthetic credentials in temporary directories and do not
open deployment secrets. They exercise bootstrap persistence, modes, env/state
consistency, concurrent calls, interrupted env repair, corrupt/lost state and
symlink rejection. Migration tests evaluate the real Nix-generated shell, then
execute it against inert Podman command-boundary stubs: DB/Redis failure blocks
migration and migration errors propagate. They do not run Podman or containers.
The isolated NixOS module evaluation checks all six OCI definitions, generated
unit text, dependencies, pins, mounts, environment and disabled-by-default mode.

New untracked files need inclusion in the eventual integration commit; a
Git-backed `.#` cannot see them until tracked. Use a `path:` flake reference for
untracked-file host checks if appropriate. No source build, activation, remote
operation, real migrations or login/upload/offline acceptance tests are performed
by these checks. The parent must validate those after full proxy integration.
