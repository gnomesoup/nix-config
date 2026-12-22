# Cantonica Wi-Fi chooser

## Integration interface

```nix
wifi = pkgs.callPackage ./wifi/package.nix { };
```

The package provides `bin/cantonica-wifi` (manual open) and
`bin/cantonica-wifi --watch` (persistent, initially hidden watcher). Both use
Gtk.Application D-Bus forwarding to the **same instance**. The exact application
ID / native Wayland `app_id` is **`com.mmjo.cantonica.wifi`**. The title is
`Wi-Fi · Cantonica`.

Run the watcher inside the unprivileged `kiosk` graphical session with its
Wayland and session-bus environment. No root helper, privileges, Polkit rules,
activation, or services are supplied by this directory. NetworkManager must be
enabled separately. The parent module must allow the active local kiosk session
to scan, control networking and modify its **own** connection profiles. New
profiles explicitly carry `connection.permissions = [ "user:kiosk:" ]` and
`autoconnect = true`; they are never system-wide profiles. Saved profiles are
activated as-is; entering a replacement password updates that existing profile
before reactivation. Editing a system-owned saved profile can be refused by the
intentionally restricted Polkit policy; the UI reports a fixed permissions error
rather than escalating or duplicating the profile.

GTK3/libnm GI, GTK resources, Python, and the absolute procps `pkill` path are
wrapped by the package. wvkbd is supplied by the kiosk module, not launched here.
The Keyboard button sends SIGRTMIN to toggle `wvkbd-mobintl`, as the current
user, matching the device bar rather than tracking a private visibility flag.
Closing or connecting sends SIGUSR1 to hide the keyboard.

## Behaviour

- The watcher waits **45 monotonic seconds** without an activated Wi-Fi device
  with an active AP. NetworkManager handles normal autoconnection during this
  grace period. Ethernet or global internet connectivity is not consulted.
  An internet/server/AI failure while Wi-Fi remains associated never opens it.
- An automatic presentation or dismissal suppresses further automatic popups
  until a real activated Wi-Fi connection has been observed and subsequently
  lost. Manual invocation always presents the existing window, or creates one
  if it was closed. Duplicate watcher invocations do not create windows.
- Nearby APs are deduplicated by raw SSID bytes **and exact privacy/WPA/RSN
  flags**, selecting the strongest AP in each group. Same-name open and secured
  networks remain separate. Non-UTF8 SSIDs retain their distinct identities;
  labels replace undecodable/control characters and never interpret markup.
- Open and RSN WPA2/WPA3 personal networks are supported, including saved
  profiles matched using libnm's AP compatibility check. WPA2/WPA3 transition
  mode prefers SAE. Enterprise, OWE, WEP, WPA1-only, and unknown key-management
  flags are explicitly unsupported; no security mode is guessed. Hidden SSIDs
  are not listed and manual SSID entry is not implemented.
- Scans, activation, and profile updates are asynchronous. Passwords are hidden
  by default, cleared on submission/close/network change, and sent only in
  in-memory GI settings to NetworkManager. No passwords are passed in shell
  commands, process arguments, application logs, or application-owned files.
  NM persists the saved credentials using its normal privileged storage.
  Python/GTK cannot promise physical memory zeroisation.
- Connection errors use fixed messages, never raw GError text. Failed activation
  and NEED_AUTH expose Retry. Closing cancels an outstanding client request,
  ignores its stale completion, and **never deletes a profile**. A connection
  already accepted by NM may continue activating after the chooser closes.
- The chooser closes only after its successful activation callback, the exact
  returned active connection, the device's completed activation, and the chosen
  SSID/security agree. An old Wi-Fi association does not close a new request.
  Scan status cannot overwrite a newer connection error, and cancellation clears
  stale operation messages.
- The cream/ink two-pane UI uses 48px+ button content areas and 64px network
  rows. The network list and connection form scroll independently; actions stay
  pinned below the form. Minimum-size tests cover a **900×500** logical viewport,
  suitable for a Surface with the keyboard reserving the lower area.
- A touch-sized × in the top-right corner always closes the chooser without
  disconnecting Wi-Fi. A separate Continue offline action appears only while
  disconnected; it dismisses recovery without disabling the radio. Both actions
  clear password entry, cancel pending client requests, and hide the keyboard.

## Verification

Build directly with this repository's **locked** nixpkgs input; do not update
`flake.lock`:

```sh
nix build --impure --no-link --print-out-paths --expr '
  let pkgs = import (builtins.getFlake (toString ./.)).inputs.nixpkgs {
    system = "x86_64-linux";
  }; in pkgs.callPackage ./hosts/cantonica/wifi/package.nix {}'
```

Every build runs the deterministic policy/libnm/async tests and real GTK widget
smoke tests under Xvfb with an isolated D-Bus session. A cross-process test starts
a hidden watcher and forwards two manual invocations, asserting one window
identity. The install check exercises the **installed wrapped executable**,
GI imports, help, invalid arguments, actual watcher startup, asynchronous NM
unavailability, and two D-Bus manual opens. Its system-bus address is deliberately
unreachable: tests do not change this host's network. Password strings in tests
are synthetic fixtures, never real network credentials. Python 3.14's upstream
PyGObject asyncio deprecation warning is filtered only in the test environment.

The pure policy tests need only standard Python:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover \
  -s hosts/cantonica/wifi -p test_policy.py -v
```

Policy tests were run red before implementing the recovery/classification
behaviour. Additional red/green regressions cover touch-sized layout, retaining
password entry across signal updates, exact kiosk-only profile permissions, and
fail-closed future key-management flags.

Remaining hardware acceptance: actual Surface radio scan/roaming, correct and
wrong-password WPA2/SAE activation, kiosk-only Polkit permissions, on-device
wvkbd/Sway sizing and touch interaction. These require the target session and a
real AP; the isolated tests intentionally do not claim to verify them.
