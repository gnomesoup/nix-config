# Mixed Nix Configuration

A nix config with multiple hosts and multiple architectures.

See the [configuration wiring diagram](docs/wiring-diagram.md) for the flake inputs,
outputs, host profiles, Home Manager profiles, shared modules, and secrets flow.

## Backups

See the [Hoth and Ferrix backup deployment guide](docs/managed-backups.md) for shared
configuration, administrator setup, and required restore acceptance gates.

## Mobile Pi access

See the [Ferrix Paseo trial guide](docs/ferrix-paseo.md) for activation, iPhone
connection, security boundaries, and the custom Ask questionnaire limitation.

## SilverBullet agent notes

Pi and Hermes share the policy in
[`agents/skills/silverbullet/SKILL.md`](agents/skills/silverbullet/SKILL.md). See the
[journal integration guide](docs/silverbullet-agent-journal.md) for automatic activity
logging, retry behavior, tests, and deployment. The
[official CLI guide](docs/silverbullet-cli.md) covers Nix-managed `sb`, protected
runtime authentication, binary transfers, and exact section edits. The
[linked-collection mover](docs/silverbullet-space-move.md) adds a reviewed, recoverable
Personal/KSP transfer command directly inside SilverBullet.

## Inigo in Zulip

See the [Zulip integration guide](docs/inigo-zulip.md) for Ferrix activation, automatic
bot provisioning, credential protection, and owner-only direct messages.

## Installation

### Nix-Darwin

Install Nix with the [official multi-user installer](https://nixos.org/download/):

```sh
sh <(curl --proto '=https' --tlsv1.2 -L https://nixos.org/nix/install) --daemon
```

clone repo and change into new directory

```sh
nix run darwin-rebuild -- switch --flake .#
```

### Apply published changes

Run `apply` in Zsh to fast-forward a clean `~/nix-config` checkout on `main`
from `origin/main`, then run the host's full system switch from that commit.
It stops on a dirty or unpublished checkout or a failed pull. `apply` accepts
only the optional `--show-trace` flag. `nrs` and `drs` still switch the local
checkout without pulling.

## Temporary Nixpkgs pin

The shared `nixpkgs` input is pinned to `3bc3e82dc9a5` because the unstable revision
`dc6ea0273c33` fails to build Microsoft GSL 4.2.2 on Apple Silicon. Its test build
treats Clang 23 lifetime warnings as errors, blocking the ONNX Runtime dependency of
Hermes Desktop on `exegol`. The pin uses the upstream package unchanged.

To check whether the pin can be removed, try the unstable branch without modifying
`flake.lock`:

```sh
nix build --no-link --no-write-lock-file \
  --override-input nixpkgs github:NixOS/nixpkgs/nixpkgs-unstable \
  .#darwinConfigurations.exegol.system
```

Once that build passes, restore `nixpkgs.url` to `github:NixOS/nixpkgs/nixpkgs-unstable`
and run `nix flake update nixpkgs`.

## Temporary Hermes Agent pin

The shared `hermes-agent` input is pinned to `18ea42187cb1`. Revision `e7fccdec2afe`
fails the `exegol` build with `ERR_PNPM_NO_OFFLINE_TARBALL` because its offline pnpm
store is missing dependencies. This workaround changes the flake revision, not the
package build.

To check whether the pin can be removed, build `exegol` with the newer input without
changing `flake.lock`:

```sh
nix build --no-link --no-write-lock-file \
  --override-input hermes-agent github:NousResearch/hermes-agent \
  .#darwinConfigurations.exegol.system
```

Once the full build passes, restore the unpinned `hermes-agent` URL and run
`nix flake update hermes-agent`.

The shared package override sets the base version to `0.23.1`, the last stable
ancestor of the pinned commit. The install stamp still stores the exact commit.
Without the override, upstream Nix stamps `0.0.0` and rejects plugins such as
Home Assistant that require a minimum Hermes version (NousResearch/hermes-agent#144616).
Recheck the base version on a repin. Remove the override once upstream stamps it
correctly, and run `nix build --no-link .#checks.x86_64-linux.hermes-version`.

Ferrix installs the official Home Assistant plugin through `hermesHomeFiles`.
Its full Hermes runtime already provides `aiohttp`; the catalog installer tries
to modify an environment that Nix owns. When removing this declaration, remove
the deployed `plugins/homeassistant` files separately: `hermesHomeFiles` does
not prune previously installed files.

## Home Manager

### Temporary `mcp-nixos` pin

The shared overlay takes `mcp-nixos` 3.0.2 from `nixpkgs-mcp-nixos`, the last working
Nixpkgs revision (`2074cc672349`). The same version fails against newer Nixpkgs
dependencies because a FastMCP OAuth storage test fails. See
[Nixpkgs issue #607352](https://github.com/NixOS/nixpkgs/issues/607352). This pin is
independent of the main `nixpkgs` input and applies to Pi's `mcp-nixos`, not Ferrix's
separate Hermes MCP package.

**Remove the pin once the unmodified package builds on the main Nixpkgs input.** After
updating that input, test it without the overlay:

```sh
nix build --no-link --inputs-from . nixpkgs#mcp-nixos
```

Test on Linux and macOS before removing the shared override. Then remove the
`nixpkgs-mcp-nixos` input and its entry in `outputs`, delete the `mcp-nixos` override in
`flake.nix`, and run `nix flake lock` to drop the unused pin.

## Local overlay

This repo defines a small local nixpkgs overlay in `flake.nix`.

Why we did this:

- `pi-coding-agent` is packaged locally under `pkgs/pi-coding-agent.nix` and is not
  being pulled directly from upstream nixpkgs.
- The overlay makes that package available through `pkgs` everywhere we use it:
  standalone Home Manager on Linux, NixOS hosts, and nix-darwin hosts.
- This keeps package resolution consistent across hosts and avoids repeating
  `callPackage ./pkgs/pi-coding-agent.nix { }` in multiple module trees.
- It also exposes the package as a normal package in the flake outputs, which makes ad
  hoc builds and debugging easier.

In short: the overlay is the shared, declarative place where repo-local packages are
added to the package set for every system.

Linux and macOS use different apply paths in this repo:

- Linux uses standalone Home Manager outputs for user-level changes.
- macOS uses `nix-darwin` as the authoritative apply path, including Home
  Manager-managed packages like Neovim.

Use these commands for day-to-day applies:

```sh
apply

# Linux equivalent
nix run github:nix-community/home-manager -- switch \
  --flake path:$PWD#mpfammatter-linux -b backup

# macOS equivalent
sudo darwin-rebuild switch --flake path:$PWD#$(scutil --get LocalHostName)
```

Using `path:$PWD` makes Nix evaluate the working tree directly, so local untracked
changes are included. After files are committed to Git, `.#...` also works again.

If you want the `home-manager` command installed permanently on Linux, run:

```sh
nix profile install github:nix-community/home-manager
```

The `apply` alias is the recommended cross-platform entrypoint. On Linux, it runs `nrs`
first and then `hms` if the NixOS rebuild succeeds. `hms` still works, but on macOS it
now dispatches to `darwin-rebuild` so packages and generated config stay aligned.

On macOS, `apply`, `hms`, and `drs` all go through `darwin-rebuild`, so Neovim binaries,
plugin packs, and generated config stay in sync.

Use `nrs` directly when you only need a full system rebuild, or `hms` directly when you
only need a standalone Home Manager switch.

## WezTerm

WezTerm is managed by Home Manager in `users/modules/wezterm.nix`. See
[the WezTerm cheatsheet](docs/wezterm-cheatsheet.md) for leader bindings and workspace
behavior.

### WezTerm on Windows

The Linux Home Manager profile exports a Windows-ready WezTerm config to:

```sh
~/.local/share/wezterm-windows
```

Apply the Linux Home Manager config to refresh that export:

```sh
nix run github:nix-community/home-manager -- switch \
  --flake path:$PWD#mpfammatter-linux -b backup
```

This copies `wezterm.lua` and the color scheme files into the export directory.

Windows WezTerm will prefer `%USERPROFILE%\.wezterm.lua` if that file exists. If Windows
is still using an old standalone config, replace it with a link to the WSL export from
PowerShell:

```powershell
if (Test-Path "$env:USERPROFILE\.wezterm.lua") {
  Rename-Item "$env:USERPROFILE\.wezterm.lua" ".wezterm.lua.old"
}
$weztermConfigPath = "$env:USERPROFILE\.config\wezterm"
if (Test-Path $weztermConfigPath) {
  Rename-Item $weztermConfigPath "wezterm.old"
}
New-Item -ItemType Directory -Force "$env:USERPROFILE\.config" | Out-Null
$wslHome = "\\wsl.localhost\NixOS\home\mpfammatter"
$weztermTarget = Join-Path $wslHome ".local\share\wezterm-windows"
New-Item -ItemType SymbolicLink -Path $weztermConfigPath -Target $weztermTarget |
  Out-Null
```

Adjust `NixOS` if the WSL distro name differs. After linking, restart Windows WezTerm or
reload its config.

## Espanso on Windows

The Linux Home Manager profile exports a Windows-ready Espanso config to:

```sh
~/.local/share/espanso-windows
```

Apply the Linux Home Manager config to refresh that export:

```sh
nix run github:nix-community/home-manager -- switch \
  --flake path:$PWD#mpfammatter-linux -b backup
```

That export includes the public match files and the rendered `private.yml`, so treat it
as secret material.

### Link Windows Espanso to the exported config

This part is manual and only needs to be done once on Windows.

1. Stop Espanso on Windows.
2. Back up or remove `%AppData%\espanso`.
3. Find your WSL distro name with:

```powershell
wsl -l
```

4. Create a directory symlink pointing Espanso at the WSL export:

```powershell
$wslHome = "\\wsl.localhost\NixOS\home\mpfammatter"
$espansoTarget = Join-Path $wslHome ".local\share\espanso-windows"
New-Item -ItemType SymbolicLink -Path "$env:APPDATA\espanso" -Target $espansoTarget |
  Out-Null
```

Use a directory symlink, not a junction, because `\\wsl$\...` is a UNC path.

Depending on your Windows settings, creating the symlink may require an elevated shell
or Developer Mode.

## PowerToys on Windows (jedha)

The `jedha` Home Manager profile exports managed PowerToys files to:

```sh
~/.local/share/powertoys-windows
```

Currently this manages the PowerToys Keyboard Manager profile that remaps
`Win+A/C/P/V/X/Z` to `Ctrl+A/C/P/V/X/Z` and `Win+1..9` to WezTerm's default
`Ctrl+Shift+1..9` tab shortcuts. `Win+0` is not remapped.

Apply the `jedha` NixOS config to refresh that export:

```sh
sudo nixos-rebuild switch --flake .#jedha
```

Link the Windows PowerToys Keyboard Manager directory to the WSL export from PowerShell
after quitting PowerToys:

```powershell
$keyboardManagerPath = "$env:LOCALAPPDATA\Microsoft\PowerToys\Keyboard Manager"
if (Test-Path $keyboardManagerPath) {
  Rename-Item $keyboardManagerPath "Keyboard Manager.old"
}
$wslHome = "\\wsl.localhost\NixOS\home\mpfammatter"
$keyboardTarget = Join-Path $wslHome ".local\share\powertoys-windows\Keyboard Manager"
New-Item -ItemType SymbolicLink -Path $keyboardManagerPath -Target $keyboardTarget |
  Out-Null
```

Use a directory symlink, not a junction, because the target is a UNC path. Avoid linking
the whole PowerToys settings directory; it contains mutable runtime state and
version-specific files.
