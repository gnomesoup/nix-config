# Independent Carved case checks on Ferrix

`hosts/ferrix/carved-case-watch.nix` installs a deterministic Python checker and
its own systemd service and timer. It does not run an agent, start the gateway,
load the Zulip credential, or depend on Zulip provisioning. The gateway retains
its hard `Requires=` dependency on `inigo-zulip-provision.service`.

## Schedule and delivery

- Unit: `inigo-carved-case-watch.timer`.
- Every 15 minutes, Monday through Friday, from 11:00 through 14:45 in
  `America/New_York`, matching the previous Hermes cron schedule.
- Missed ticks are not replayed at boot outside that window.
- The service runs as `inigo`, using the existing `proton` Himalaya account and
  its existing protected Bridge configuration. No new mail credential is created
  or copied into Nix, environment variables, or command arguments.
- New qualifying cases are emailed directly from `inigo@mmjo.com` to the existing
  watch state's recipient. An unchanged listing produces no mail.

The monitored collections remain iPhone 18 Pro solid wood and Live Edge. The
checker preserves the existing seen IDs, high-water marks, and baseline at
`/var/lib/inigo/.hermes/price-watches/carved-iphone-18-pro.json`. It refuses to
invent a missing baseline or reset an existing one. Do not run `--baseline`
during this migration.

The state lock serializes overlapping executions. SMTP-accepted alerts are
persisted before the optional Sent lookup, so an IMAP failure cannot cause a
retry of an already recorded send. This is not an exactly-once SMTP guarantee:
a crash between SMTP acceptance and the state write remains ambiguous. Fetch
and SMTP failures do not advance the last-good baseline.

## Migration and activation

The former gateway-hosted job is `0837b29533c3`, named
**Carved iPhone 18 Pro new slices**. Pause that exact job when handing over to the
new timer; leave unrelated jobs alone. Retain it paused for rollback instead of
deleting its history. The old runtime script need not be removed and is no
longer the scheduled executable.

Build and validate the checker and generated units without activation:

```sh
configuration="path:$PWD#nixosConfigurations.ferrix.config"
nix build --no-link \
  "$configuration.system.build.inigoCarvedCaseWatch" \
  "$configuration.system.build.inigoCarvedCaseWatchUnitCheck"
nix build --no-link "$configuration.system.build.toplevel"
```

The full system build includes the generated-unit regression check. It verifies
that the gateway still requires successful Zulip provisioning and that neither
the checker nor its timer depends on the gateway, backend, Zulip, or provisioner.
The checker package runs isolated source and installed-output tests without
contacting Carved, sending mail, or modifying the real baseline.

An administrator activates the configuration on Ferrix:

```sh
sudo nixos-rebuild switch --flake "path:$PWD#ferrix"
```

That switch still reports a failure if Zulip provisioning fails. Diagnose the
chat error separately; verify the independent timer rather than inferring its
status from the rebuild's overall exit code:

```sh
systemctl is-active inigo-carved-case-watch.timer
systemctl list-timers --all inigo-carved-case-watch.timer
systemctl show inigo-carved-case-watch.service -p Requires -p Wants -p After
journalctl -u inigo-carved-case-watch.service -n 40 --no-pager
```

A successful oneshot becomes inactive between checks; that is not a failed
watch. A running timer and its next deadline prove scheduling, not a completed
fetch or delivered mail. After the next scheduled check, verify the service
result and that the existing state's `last_checked_at` advanced. If an alert was
sent, verify its matching recipient, subject, and send time in Bridge's Sent
mailbox; that confirms the outgoing copy, not arrival in the recipient's inbox.
