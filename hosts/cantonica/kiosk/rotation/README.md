# Cantonica rotation helper

Package: `pkgs.callPackage ./rotation/package.nix { }` (relative to `kiosk/`).
Executable: `bin/cantonica-rotation`.

## Exact interface

```text
cantonica-rotation daemon [--output NAME] [--swaymsg ABSOLUTE_PATH]
cantonica-rotation status
cantonica-rotation apply {normal,bottom-up,left-up,right-up} [--output NAME] [--swaymsg ABSOLUTE_PATH]
```

- `daemon` is one long-lived user process. `SIGUSR1` toggles rotation lock;
  `SIGTERM`/`SIGINT` release the accelerometer and exit. Locking never rotates;
  unlocking immediately attempts the latest valid sensor reading. Lock persists
  across daemon restarts within the same runtime directory, not across boots.
- `status` emits a single Waybar JSON object with `text`, `tooltip`, and `class`.
  Text is `Auto`, `Locked`, or `Offline`. Configure Waybar `return-type = json`
  and an interval (e.g. one second). Missing/corrupt state is `Offline`.
- `apply` uses the real Sway backend once without GI, a system bus, or state
  access. It intentionally bypasses the daemon lock, for isolated native tests;
  do not wire it to production bar actions. Exit status: 0 = applied and verified
  (including chooser geometry), 1 = unavailable/failed, 2 = invalid CLI syntax.
- The output defaults to **eDP-1**. An explicit literal name such as
  `--output HEADLESS-1` permits isolated native tests. Output selectors, spaces,
  and command punctuation are rejected. `--swaymsg` must be an absolute path.
  The Nix wrapper supplies a pinned path in `CANTONICA_SWAYMSG`; source execution
  requires that variable or `--swaymsg`. No ambient executable lookup or shell.
- `SWAYSOCK` must refer to the existing session. `XDG_RUNTIME_DIR` is required
  by `daemon`/`status`. Private state is
  `$XDG_RUNTIME_DIR/inigo-rotation/state.json` (0700 directory, atomic 0600 file).
  A lifetime flock prevents two daemons sharing this state directory.

## Parent integration

Provide a kiosk-only systemd user service (`ConditionUser=kiosk`, `Restart=always`,
`RestartSec=2`, `PartOf`/`After=sway-session.target`) whose ExecStart is
`.../bin/cantonica-rotation daemon`. Import the compositor environment before
starting it; restart it with the Sway session when the IPC socket changes.
The helper never restarts, reloads, kills, or reopens the browser or compositor.

Bar click example (use the parent's actual chosen unit name):

```text
systemctl --user kill --kill-whom=main --signal=SIGUSR1 inigo-rotation.service
```

The parent must declare these compositor mappings, including for hotplugged
inputs; Sway handles the output transform, so do **not** also set a calibration
matrix:

```text
input type:touch map_to_output eDP-1
input type:tablet_tool map_to_output eDP-1
```

The parent also owns the initial `for_window` floating geometry rule. After
rotation, the helper searches only `app_id=com.mmjo.cantonica.wifi` and targets
its numeric container IDs, leaving browser containers untouched. It uses the
post-transform output's logical rect: width=86%, x=output.x+7%, y=output.y+76,
height=min(500, output.height-76-300), in pixels, rounded to integral coordinates.
These values reserve the 300-logical-pixel keyboard. Geometry is cached only
on success, and retried for output/window changes or failed IPC.

## Sensor and recovery behavior

One ClaimAccelerometer per observed SensorProxy owner, property-change signals,
and ReleaseAccelerometer on normal exit. No sensor polling or repeated claim
loop. Sensor disappearance cancels pending work and clears stale readings;
reappearance claims once and consumes the new owner's cached properties.
Authorization/claim failure exits for the service supervisor to retry, with
fixed messages rather than raw exception or device/input logging.

Valid readings debounce for 400 ms; unknown/undefined values are ignored.
A 2-second watchdog reconciles **Sway only**, recovering transient IPC failures,
output disappearance/reappearance, and incorrect transforms without trusting a
previous success. It does not bypass debounce or lock. Sway subprocesses each
have a 2-second timeout; claim/release have 3-second timeouts (Gio proxy initial
property loading uses its bounded default timeout). A new compositor socket
requires the parent session unit/environment restart described above.

Mapping is normal→normal, bottom-up→180, left-up→270, right-up→90.
Verified against the pinned Sway 1.12 installed `sway-output(5)`: its rotation
angles are clockwise. Primary references:

- https://hadess.pages.freedesktop.org/iio-sensor-proxy/gdbus-net.hadess.SensorProxy.html
- https://github.com/swaywm/sway/blob/1.12/sway/sway-output.5.scd

## Verification

```sh
cd hosts/cantonica/kiosk/rotation
python3 -B -m unittest discover -v
```

The package runs those bus-free policy/backend/state/mock-Gio tests, verifies
native Gio imports, then exercises the **installed executable** against a real
Gio synthetic SensorProxy on an isolated `dbus-run-session` bus. That check covers
claim-once, PropertiesChanged, SIGUSR1, name disappearance/reappearance without
process restart, clean release, and atomic state. It never accesses the host's
system bus or radio.

Native Sway acceptance can use:

```sh
.../bin/cantonica-rotation apply left-up --output HEADLESS-1
.../bin/cantonica-rotation apply normal --output HEADLESS-1
```

This directory does not activate any user unit. Physical rotation/touch,
active-session Polkit, native chooser geometry, and preservation of the live
browser remain parent integration/device acceptance tests.
