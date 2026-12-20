# Cantonica

Microsoft Surface Pro (2017), model 1796, Core m3-7Y30, 4 GB RAM, 128 GB SSD.
The SSD was erased with approval and NixOS installed through the graphical
installer. The installed system state version is 26.11.

## Current stage

This host is a console bootstrap, not yet the graphical wardrobe appliance.
It retains systemd-boot, EFI variable access, NetworkManager, the existing
administrator account/password, and the photographed filesystem identifiers.
It adds Git, diagnostic tools, compressed swap, and conservative build limits.
Tailscale is enabled, with interactive enrollment required on the Surface.
Surface touch support, the kiosk, Wardrowbe, and backups are not yet configured.

The timezone defaults to America/New_York; confirm it during deployment.
No general-purpose Home Manager profile is imported, and no SSH server is
opened. Existing NetworkManager connection profiles remain on the device;
Wi-Fi passwords do not belong in Git or the Nix store.

## Tailscale enrollment

After applying this host configuration, run `sudo tailscale up` on the Surface.
Open the displayed enrollment URL on another device and sign in to the intended
tailnet. Do not send authentication keys or enrollment links into chat or Git.
Verify with `tailscale status` and `tailscale ip -4` on the Surface.

This enables network membership only. It does not enable OpenSSH, Tailscale SSH,
subnet routing, an exit node, or direct shell access for Inigo. Those require
separate authorization and access configuration.

## Target appliance

- Automatically enter a minimal Wayland session and show Wardrowbe full-screen.
- Host Wardrowbe and its persistent database/photos on the Surface SSD.
- Use another machine for AI inference; do not load a local model here.
- Keep working as a local wardrobe when the network or AI service is unavailable.
- Add authenticated remote administration and database/photo backups to Hoth.
- Verify touch support and on-screen typing on the actual Surface.

## Wi-Fi recovery interface

Requested behavior, not implemented by the console bootstrap:

- Let NetworkManager try saved connections during startup, with a grace period
  before showing a connection dialog.
- If no usable Wi-Fi connection is established, show a touch-friendly network
  chooser above the kiosk, with signal/security indicators, refresh, password
  entry, and an on-screen keyboard.
- Save credentials through NetworkManager on the device, not in Nix configuration.
- Keep the prompt open on authentication failure and show a useful error.
- Provide a cancel/offline option that returns to the local wardrobe, without
  repeatedly reopening the dialog after dismissal.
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

## Validation

New files are untracked until explicitly committed. Use the path flake reference
for validation without staging them just to make Nix see them:

```sh
nix build path:$PWD#checks.x86_64-linux.cantonica-base --no-link
nix build path:$PWD#nixosConfigurations.cantonica.config.system.build.toplevel \
  --no-link
```

Build success is not activation. Before the first switch, compare the filesystem
UUIDs in this repository with the installed hardware configuration directly.
The swap UUID contains `757d99a14d9d`, correcting an earlier chat transcription.

After an authorized commit and push, pull on the Surface, build, and test before
switching. Preserve console access and verify the administrator can still use
sudo, Wi-Fi remains connected, and the hostname is cantonica.
