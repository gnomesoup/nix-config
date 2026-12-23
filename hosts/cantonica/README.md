# Cantonica

Microsoft Surface Pro (2017), model 1796, Core m3-7Y30, 4 GB RAM, 128 GB SSD.
The SSD was erased with approval and NixOS installed through the graphical
installer. The installed system state version is 26.11.

## Current stage

This configuration includes the base system, graphical kiosk, and Wardrowbe with
local password authentication. Application activation and live acceptance must
be verified separately from source evaluation and package checks.
It retains systemd-boot, EFI variable access, NetworkManager, the existing
administrator account/password, and the photographed filesystem identifiers.
It adds Git, diagnostic tools, compressed swap, and conservative build limits.
Tailscale is enabled, with interactive enrollment required on the Surface.
The Surface-patched 6.18.60 kernel is active. Finger taps and opening the Wi-Fi
dialog have been verified on the physical touchscreen; stylus input and actual
on-screen keyboard typing still require acceptance.
Backups are not yet configured.

The timezone defaults to America/New_York; confirm it during deployment.
No general-purpose Home Manager profile is imported. Temporary SSH access is
restricted as documented below. Existing NetworkManager profiles remain on-device;
Wi-Fi passwords do not belong in Git or the Nix store.

## Wardrowbe

The public browser origin is `https://wardrobe.mmjo.com`, through Traefik on
Kamino. The kiosk retains `https://cantonica.tailbb897.ts.net`, mapped to loopback
on Cantonica, so local password login and browsing do not need Kamino, public
DNS, or internet. Other permitted Tailnet clients can use the latter URL too.
HTTPS is opened only on `tailscale0`, not the LAN or global firewall.

Traefik must preserve HTTP Host `wardrobe.mmjo.com` while connecting to
`https://cantonica.tailbb897.ts.net:443`, with upstream TLS verification enabled.
Cantonica keeps its cached Tailscale certificate; Kamino manages the public
certificate. Do not point Traefik at the private frontend/API ports. Only Kamino's
Tailscale addresses are trusted to forward client IPs for authentication controls.

Each hostname has its own frontend process and domain-scoped login cookies.
This avoids NextAuth's single canonical URL sending public logouts to Tailscale,
or local logouts to the internet. Both use the same accounts, database, photos,
and existing secrets; Angela's password and wardrobe do not need migration.
Login sessions, browser drafts, and upload queues remain separate per origin.
Logging out on one hostname does not log out the other. Notification links use
the public URL. The tablet's local URL is deliberately unchanged.

Authelia supplies local password login and Nginx authenticates both frontend and
API requests. Client identity headers are replaced; the existing shared secret
is delivered at runtime, never embedded in the Nix store. Application Bearer
headers remain intact. Neither automatic login nor development login is enabled.
There is no usable default password. After deployment, set the password locally:

```sh
sudo wardrowbe-password
```

The initial username is `angela`, displayed as **Angela**. The helper prompts
twice without echo, requires at least 12 characters, and preserves the password
across restarts. Its technical account address is local metadata, not a real
person's inferred email address.
Never send the password through chat or pass it as a command-line argument.

Only Angela is provisioned initially. Additional independent logins can be added
later with `sudo wardrowbe-password --add USERNAME`; reset an existing account with
`sudo wardrowbe-password USERNAME`. These commands prompt for passwords locally,
preserve other users and take effect without a rebuild. The default command
continues to target Angela. Adding a login does not share her Wardrowbe identity.

The seven digest-pinned Podman containers keep PostgreSQL, Redis, photos and both
job workers local. The additional public frontend reuses the same image and has
the same 256 MiB memory ceiling as the local frontend. Schema migration is gated
on local DB/queue readiness. Only the frontend/API loopback ports are published:
local frontend `18080`, API `18081`, public frontend `18082`. The HTTPS proxy is
the network entry point. Persistent data lives under `/var/lib/wardrowbe` and
`/var/lib/authelia-wardrowbe`; back up the databases, photos and credential state
together before upgrades. Cached images and a valid cached TLS certificate are
required for an offline boot. Certificate renewal is best-effort and must not
start Nginx from inside its own bootstrap dependency.

Ollama runs off-host through `https://ksp-d050.tailbb897.ts.net:8444/v1`, using
`qwen3.5:9b` for images and text with one tagging job at a time. AI reachability
does not gate local startup. Uploads can skip AI; enabled AI jobs can fail after
retries if the Windows host is unavailable, rather than remaining queued forever.
Actual upload/tagging, local password login/logout, memory use and disconnected
reboot acceptance remain deployment checks, not conclusions from module tests.

Core/auth integration details and helper tests are in
`wardrowbe/core/README.md` and `wardrowbe/auth/README.md`.

## Kiosk shell

### Surface hardware

Cantonica imports the pinned nixos-hardware `microsoft-surface-pro-intel` module.
It selects the upstream Surface LTS branch and explicitly enables `iptsd`.
The current hardware input supplies the Surface-patched 6.18.60 kernel; the
previous stock kernel was 6.18.63. This is a hardware-support branch change, not
an update of the existing stock kernel. Other hosts do not import this module,
and existing flake inputs remain pinned to their previous revisions.

The generated kernel configuration is checked for IPTS, HID raw access, uinput,
MEI, NVMe, ext4, and the existing Marvell Wi-Fi driver. These checks do not prove
the hardware works. The first full kernel build may take a long time. Locally
built unsigned closures cannot be copied into Cantonica's Nix store by the
restricted account; the approved rebuild helper builds the committed source on
the Surface instead, without weakening signature verification or adding trust keys.

A kernel change requires a real reboot. The systemd-boot menu retains five
generations; choose the previous stock-kernel generation if the new kernel
cannot boot or loses networking. Keep the Type Cover available. After reboot,
verify the running kernel, iptsd device-triggered units, touchscreen input
devices, finger taps, keyboard typing, Wi-Fi, and battery reporting. Do not
infer touchscreen support merely from Type Cover touchpad detection.

### Session

The declared kiosk uses greetd autologin into Sway as the password-locked
`kiosk` account. That account has no sudo, wheel, or networkmanager membership.
It starts Chromium in app mode with a persistent profile, an always-visible
64-pixel device bar, and wvkbd. There is no browser address bar or desktop shell.
The fallback setup screen labels Wardrowbe and AI as not configured. With the
application enabled, Chromium waits for the local HTTPS login gateway and opens
Wardrowbe. Home matches the browser's verified app ID, independent of login-page
or application titles; it must not match an unrelated Chromium window.

The top bar opens Wi-Fi recovery and toggles the keyboard. Ctrl+Alt+W and
Ctrl+Alt+K provide physical-keyboard equivalents; Ctrl+Alt+R restarts the browser.
The browser, bar, keyboard, and Wi-Fi watcher are supervised user services
restricted to the kiosk account. The compositor session restarts after exit.
The host-scoped keyboard package backports Marcus Ramberg's proposed
[wvkbd PR #126](https://github.com/jjsullivan5196/wvkbd/pull/126), based on commit
`8b325e03f266d0e75c005baf3d04d095e89a8bcd`. This is an unmerged upstream fix,
not a release upgrade. It guards reentrant automatic activation and defers hide
and resize-restart requests until construction finishes, preventing orphaned
keyboard surfaces from stacking. The package build compiles regression fixtures
against the actual patched lifecycle functions; the isolated Wayland smoke also
checks repeated input focus and at most one keyboard surface. Automatic pop-up
and the shared show/hide/toggle controls remain enabled.
The custom English layout uses three familiar four-row pages: QWERTY letters,
`123` numbers/punctuation, and `#+=` symbols, with `ABC` returning to letters.
Shift, Backspace, a wide space bar and Return remain; desktop control/navigation
keys are omitted. This is an iPhone-style layout, not Apple's keyboard software:
there is no predictive text, autocorrect, dictation or emoji picker. A small
local companion patch clears modifiers when changing pages and releases the
modifiers synthesized by symbol keys. It also makes the latest visibility request
win when focus changes during construction. The native input test checks every printed
character key, page switching, Shift/space, Backspace/Return and no stuck keys.
The internal display uses scale 2. The kiosk-only rotation service claims the
local accelerometer and debounces orientation changes for 400 ms. The verified
sensor reports `normal` with the keyboard connector at the bottom and `left-up`
with it on the left; these map to Sway `normal` and `270`. Opposite orientations
map to `180` and `90`. Touch and stylus devices map to the internal output so
their coordinates follow Sway's transform; no second calibration transform is
applied. Physical touch alignment in each orientation remains an acceptance test.

The top-bar **Auto** button locks the current orientation and becomes **Locked**;
tap it again to immediately follow the latest sensor reading. Lock survives a
rotation-service restart within the current boot, not a reboot. **Offline** means
the service is not running. Missing/undefined readings leave the display unchanged.
The service releases its sensor claim on clean shutdown and reclaims on sensor
service recovery. It never restarts the browser or compositor. Wi-Fi dialog
geometry is reconciled above the keyboard after rotation; the keyboard itself
adapts to the output dimensions while retaining the same three familiar pages.
The Wi-Fi dialog stays above the 300-pixel keyboard at the Surface's 1368x912
logical resolution. Chromium password saving, browser sign-in, and sync are
disabled by managed policy; its private profile remains persistent for later
application sessions. App mode is presentation, not a general browser sandbox.
The startup hook retries transient environment/target failures while its
compositor remains alive; it does not restart services for a dead display.
The fallback session explicitly reuses the existing greetd PAM service so a
same-boot daemon restart does not select the absent greetd-greeter policy.

Kiosk configuration changes are declarative. The compositor reads
`/etc/cantonica/sway.conf`, and a user unit reloads it when the source changes.
The local active kiosk session can scan, activate connections, change Wi-Fi radio
state, and create its own saved profiles through Polkit. It cannot modify system
profiles, global DNS, the hostname, or disable networking globally. No HTTP
control server or new network-facing management endpoint is added.

On boot, the graphical session takes over tty1. When first switching from the
console bootstrap, start the graphical target or reboot. Updates do not
automatically restart an existing greetd session; startup-hook changes require
an administrator to restart greetd or reboot. The administrator can reach a console with
Ctrl+Alt+F2; existing Tailscale/temporary SSH access stays available. Test actual
touch input separately; success under headless Wayland does not prove the
Surface touchscreen driver works.

## Tailscale enrollment

After applying this host configuration, run `sudo tailscale up` on the Surface.
Open the displayed enrollment URL on another device and sign in to the intended
tailnet. Do not send authentication keys or enrollment links into chat or Git.
Verify with `tailscale status` and `tailscale ip -4` on the Surface.

Tailscale itself does not enable Tailscale SSH, subnet routing, or an exit node.
OpenSSH access is described below.

## Administrator SSH access

`ssh.nix` authorizes the supplied Exegol public key for `mpfammatter` permanently.
Only the public key belongs in this configuration; the private key stays on the
client. This authorization does not depend on Inigo's temporary-access option.

From an authorized client connected to the tailnet:

```sh
ssh mpfammatter@100.123.172.42
sudo wardrowbe-password
```

The SSH session supports an interactive terminal. Sudo uses the administrator's
existing NixOS password; no new passwordless sudo grant is added. TCP22 is open
only on `tailscale0`, not Wi-Fi/LAN. SSH password/root login and forwarding remain
disabled, and only root-managed authorized-key files are used.

Home Manager's `users/modules/ssh.nix` separately consumes SOPS-managed client
host configuration. It does not authorize incoming SSH or distribute this
client's private key; no SOPS change or private-key copy is required here.

## Temporary Inigo access

`cantonica.temporaryInigoAccess.enable` enables a temporary `inigo` account
for the current setup session. That account accepts only Inigo's temporary key,
only from its current Tailscale address, 100.69.193.7. The key expires for new
logins at 2026-12-23 05:00:00 UTC. Existing sessions are not killed by key expiry;
do not use persistent SSH connection multiplexing for this access.

TCP port 22 is opened only on tailscale0, not on Wi-Fi/LAN. Password and root
logins and SSH forwarding are disabled. Only the root-managed authorized-key
file is trusted; keys placed in the account's home are ignored. The account
remains outside wheel. Its systemd-journal membership permits diagnostics without
sudo; logs and commands must not expose credentials.

The user authorized full passwordless sudo on **Cantonica only**, ending at
2026-12-23 05:00:00 UTC. A single native sudoers rule replaces the former
command-specific grant. It allows all commands and run-as users/groups, including
reboots, with `NOTAFTER=20261223045959Z`: sudo's inclusive timestamp is the last
second before the deadline. Sudo rejects new invocations after expiry even from
an SSH session that remains connected. Existing root processes are not killed.
Full root is administrative trust, not containment against a malicious root
process changing the policy. Direct root SSH login remains disabled.

The `cantonica-sudoers` package exposes the same parser-validated sudoers file
used by the NixOS configuration. The administrator can bootstrap it locally,
without waiting for the kernel build, using:

```sh
test "$(uname -n)" = cantonica &&
sudo install -o root -g root -m 0440 -T \
  "$(nix build --refresh --no-link --print-out-paths \
    github:gnomesoup/nix-config/main#cantonica-sudoers)" /etc/sudoers
```

This deliberately replaces the managed sudoers link with the newly generated
policy. A subsequent authorized NixOS switch restores declarative ownership.
Do not reboot into the old generation before that switch, since its activation
would restore the old policy. Verify the grant remotely with `sudo -n id -u`
before relying on it. Password entry belongs in the local sudo prompt, not chat.

If the temporary SSH key must be replaced, the local administrator can recover
access without compiling a kernel:

```sh
cd ~/nix-config && git pull --ff-only
sudo bash hosts/cantonica/restore-ssh.sh
```

The helper installs the same restricted public key declared by Nix, refuses
other hosts and expired access, and prints the existing SSH host fingerprint.
It replaces the managed key-file link without modifying its Nix store target.
It does not change sudo or SSH daemon policy. Older built system closures still
contain their original key; activation of one requires reapplying the helper.
Keep the private key outside automatically pruned scratch storage until access
ends; never put it in this repository.

The optional `cantonica-switch` command remains a convenience for rebuilding
the fixed repository with `--refresh`, lock-file writes disabled, and conservative
resource limits; it is no longer the sudo authorization boundary. Prefer an
immutable revision when a deployment must use an exact reviewed snapshot.

For early revocation, set `cantonica.temporaryInigoAccess.enable = false`, rebuild,
and have the administrator run `sudo loginctl terminate-user inigo` to end any
existing sessions. Disabling removes Inigo's managed key, SSH allowlist entry,
sudo rule and switch helper. Administrator SSH and its Tailnet-only firewall
opening remain available. With mutable users the local account/home may remain;
delete those only if explicitly desired. Update the
active-access assertions in check.nix when retiring the temporary access.

## Target appliance

- Automatically enter a minimal Wayland session and show Wardrowbe full-screen.
- Host Wardrowbe and its persistent database/photos on the Surface SSD.
- Use another machine for AI inference; do not load a local model here.
- Keep working as a local wardrobe when the network or AI service is unavailable.
- Add authenticated remote administration and database/photo backups to Hoth.
- Verify touch support and on-screen typing on the actual Surface.

## Wi-Fi recovery interface

Implemented by the declared kiosk; physical-device acceptance remains pending:

- Let NetworkManager try saved connections during startup, with a grace period
  before showing a connection dialog.
- If no usable Wi-Fi connection is established, show a touch-friendly network
  chooser above the kiosk, with signal/security indicators, refresh, password
  entry, and an on-screen keyboard.
- Save credentials through NetworkManager on the device, not in Nix configuration.
- Keep the prompt open on authentication failure and show a useful error.
- Provide a top-right close control and a separate Continue offline action,
  without repeatedly reopening the dialog after dismissal or disconnecting Wi-Fi.
- Provide a persistent touch-accessible Wi-Fi button to reopen the chooser.
- Close the chooser and return to Wardrowbe when a connection succeeds.
- Distinguish disconnected Wi-Fi from internet, captive-portal, DNS, and remote
  AI failures. Do not reopen the chooser just because a connectivity probe or
  the AI server fails while Wi-Fi remains associated.
- Permit management only by the dedicated local session via narrowly scoped
  NetworkManager/Polkit permissions; do not give the kiosk account sudo.

Test saved-network startup, missing network, wrong password, successful reconnect,
network loss, manual selection, cancellation, and remote AI failure. Verify every
operation can be completed by touch without a Type Cover.

The isolated package tests and headless rendering do not establish that logind
marks the real user-service process as active/local for Polkit. Verify this on
the Surface before declaring Wi-Fi connection setup complete.
Repeat that check after restarting greetd: its fallback session uses the greeter
session class rather than the initial autologin's user class.

## Validation

New files are untracked until explicitly committed. Use the path flake reference
for validation without staging them just to make Nix see them:

```sh
nix build path:$PWD#checks.x86_64-linux.cantonica-base --no-link
nix build path:$PWD#nixosConfigurations.cantonica.config.system.build.toplevel \
  --no-link
```

The base check includes the actual generated NetworkManager policy and startup
hook retry tests. The Wi-Fi package runs policy, GI, async, GTK, and installed
wrapper tests. To render the built clients in an isolated headless Wayland
session, without touching this host's seat or Wi-Fi, run from the repo root:

```sh
nix eval --impure --json --expr '
  let f = builtins.getFlake ("path:" + toString ./.);
  in import ./hosts/cantonica/kiosk/smoke-paths.nix {
    cantonica = f.nixosConfigurations.cantonica;
  }' > "$TMPDIR/cantonica-kiosk-paths.json"
python3 -c '
import json, subprocess, sys
p = json.load(open(sys.argv[1]))
command = [p["dbus"] + "/bin/dbus-run-session",
           "--config-file=" + p["dbus"] + "/share/dbus-1/session.conf", "--",
           p["python"] + "/bin/python",
           "hosts/cantonica/kiosk/wayland_smoke.py", sys.argv[1]]
raise SystemExit(subprocess.run(command).returncode)
' "$TMPDIR/cantonica-kiosk-paths.json"
```

Screenshots and failure diagnostics are retained under TMPDIR, which must be
set to the agent's scratch directory. The test verifies the intended native
window IDs, Home destination against an unrelated Chromium app, single-instance
Wi-Fi reopening, and dialog bounds above the keyboard. It does not run greetd
or a real systemd-user session; hardware activation and touch typing remain
separate acceptance tests.

Build success is not activation. Before the first switch, compare the filesystem
UUIDs in this repository with the installed hardware configuration directly.
The swap UUID contains `757d99a14d9d`, correcting an earlier chat transcription.

After an authorized commit and push, pull on the Surface, build, and test before
switching. Preserve console access and verify the administrator can still use
sudo, Wi-Fi remains connected, and the hostname is cantonica.
