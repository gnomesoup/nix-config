# AGENT OPERATIONS GUIDE

This repository manages multi-host NixOS, nix-darwin, and home-manager configurations.
Treat changes as infrastructure updates: prefer declarative changes and reversible
edits.

## Mission & Mindset

- Prioritize reproducibility; every manual tweak should become a module or option.
- Default to the least privilege that satisfies the task; surface security tradeoffs.
- Reserve `hosts/*` customizations for genuine host requirements. Fix regressions in
  shared packages or modules at the shared layer, not with one-off host overrides.
- When in doubt, run `nix flake check` before pushing; assume CI mirrors that flow.
- Document assumptions inside modules rather than commit messages.

## Repository Layout

- `flake.nix` wires inputs (nixpkgs, nix-darwin, home-manager, sops-nix, nixvim).
- `hosts/<name>/default.nix` contains machine-specific modules; hardware files live
  adjacent.
- `hosts/modules/` provides reusable building blocks (fonts, nixvim, appleDefaults,
  etc.).
- `users/*.nix` define home-manager profiles plus shared module fragments under
  `users/modules`.
- `secrets/` stores sops-encrypted material; never commit decrypted data.
- `readme.md` covers quick start; expand on details here when you learn new patterns.

## Toolchain & Environment

- Requires Nix flakes (`nix` >= 2.18) and `darwin-rebuild` or `nixos-rebuild` depending
  on host.
- Home-manager is consumed as a module; do not run standalone commands unless necessary.
- Formatting relies on `nixfmt-rfc-style` plus `nixpkgs-fmt`; they can be invoked via
  `nix fmt`.
- Preferred shells are zsh + starship; alias files live under `users/modules/zsh.nix`.
- Keep Determinate Systems installers in mind when touching flake inputs.
- When researching or editing Nix configurations, connect to the `nixos` MCP server
  first and use `nixos_nix` for current package, option, flake, Home Manager, and
  nix-darwin information. Prefer it over `nix search` or `nix eval` for discovery;
  continue using local `nix eval`, builds, and checks for repository-specific
  validation.

## Core Build Commands

- `nix flake show` — inspect available systems and outputs.
- `nix flake check` — run evaluation, formatting, and defined checks for all systems.
- `nixos-rebuild build --flake .#hoth` — build the NixOS configuration without
  activating.
- `nixos-rebuild test --flake .#hoth` — dry-run activation; use before touching
  production hosts.
- `nixos-rebuild switch --flake .#hoth` — activate immediately on the `hoth` host.
- `darwin-rebuild build --flake .#Coruscant` — build macOS profile offline.
- `darwin-rebuild test --flake .#Coruscant` — validate macOS changes without switching.
- `darwin-rebuild switch --flake .#Coruscant` — apply macOS changes.
- `home-manager switch --flake .#mpfammatter` — use only for debugging user profiles.
- `nix build .#darwinConfigurations.Tests-Virtual-Machine.system` — CI-friendly macOS
  build artifact.

## Targeted Tests

- `nix flake check .#nixosConfigurations.hoth` — limit checks to a single host.
- `nix flake check --impure --keep-going` — include impure bits when needed and continue
  on failure.
- `nix eval .#nixosConfigurations.hoth.config.services.samba` — spot-check option trees.
- `nix build .#checks.x86_64-linux.<checkName>` — run an individual check output once
  defined.
- `nixos-rebuild test --flake .#nixvm` — best proxy for “single test” on NixOS desktop
  hosts.

## Single-Test Equivalents

- Prefer `nix build .#checks.<system>.<checkName>` as the closest thing to a single
  test.
- For Darwin-specific checks, use `nix build .#checks.aarch64-darwin.<checkName>`.
- For Linux-specific checks, use `nix build .#checks.x86_64-linux.<checkName>`.
- If you need one module evaluation, use `nix eval` on the attribute you changed.

## Diagnostics & Debugging

- `nix flake show` first when unsure about outputs or system names.
- `nix eval .#nixosConfigurations.<host>.options.<path>` to inspect option types.
- `nix eval .#nixosConfigurations.<host>.config.<path>` to inspect resolved config.
- `journalctl -u <service>` after `*-rebuild` to validate service behavior.

## Temporary Rollbacks

- If an upstream update breaks a shared package or dependency, temporarily pin the
  smallest affected package or input to its last verified working revision in the shared
  configuration. Keep unrelated updates rather than reverting the whole lockfile.
- Don't add per-host patches, alternate packages, or disabled checks just to get a
  rebuild through. If a host needs immediate recovery, use its last working generation
  rather than making it an exception in the repo.
- Document the rollback in `readme.md`: what broke, what's pinned, the upstream issue if
  available, and how to verify and remove the pin. Remove it once the ordinary upstream
  build passes on the affected platforms.

## Lint & Formatting

- `nix fmt` — run repo-wide formatting; configure `nixfmt-rfc-style` in devShells if
  needed.
- `nix fmt hosts/hoth/default.nix` — scope formatting to a single file before
  committing.
- Prefer `nixpkgs-fmt` for quick diffs when editing on macOS; keep indentation at two
  spaces.
- Align attribute assignments and list entries as shown in existing modules.
- Use `git diff` to ensure no unexpected reformatting of large attrsets.

## Secrets & Credentials

- Secrets are encrypted with `sops-nix`; reference them via
  `config.sops.secrets.<name>.path`.
- Never stage files under `secrets/` in plain text; `.sops.yaml` should govern
  encryption (add if missing).
- Avoid printing secret paths in logs; prefer `${config.sops.secrets."foo".path}` style
  expansions.
- When testing sops changes, run
  `nix build .#nixosConfigurations.hoth.config.system.build.toplevel` locally.

## Code Style: Imports & Structure

- Module files should start with `{ pkgs, ... }:` (extend with `self`, `vars`, etc. only
  when used).
- Keep `imports` at the top, followed by package lists, service definitions, and finally
  system metadata.
- Sort imports alphabetically, grouping local modules before remote overlays when
  applicable.
- Place inline comments above the block they describe; avoid trailing comments unless
  short.
- For host files, maintain the pattern: imports → secrets → boot → nix settings →
  networking → locale → users → packages → services → footers.
- In user modules, configure `home` first, then `programs`, then `home.packages`.

## Formatting & Types

- Use two spaces for indentation; avoid tabs except when required by heredocs.
- Strings default to double quotes; prefer `''` multiline strings for shell snippets.
- Attribute names with slashes require quotes (`"borg/borg_passphrase"`).
- Lists should stay on one line when short; otherwise break into one entry per line with
  trailing comma omitted.
- Prefer explicit types (booleans, ints) over stringly values; consult `nixos-option`
  for expected types.
- Use `lib.mkDefault` for conservative defaults and `lib.mkForce` only when documented.

## Naming Conventions

- Hosts follow canon names (e.g., `hoth`, `Coruscant`); keep lowercase for Linux,
  capitalized for macOS as observed.
- Module files use kebab-case; functions or attrsets use camelCase (e.g.,
  `home.packages`).
- Secrets keys mirror directory structure (`borg/borg_passphrase`); keep names stable to
  avoid re-encryption.
- Flake outputs keep existing naming; avoid renaming hosts without updating CI
  references.
- Refer to the platform-neutral personal assistant as **Inigo**. Name assistant-owned
  resources and credentials `inigo` so they survive a future platform replacement;
  reserve `hermes` for upstream Hermes Agent implementation identifiers such as its
  flake input, NixOS module options, package/binary names, environment variables, and
  unavoidable runtime paths.

## Error Handling & Validation

- Fail fast: if an option might be unset, guard with `lib.mkDefault` or
  `lib.mkIf config.services...`.
- Prefer `assertions = [{ assertion = condition; message = "reason"; }];` for
  invariants.
- Use `lib.warn` sparingly to highlight transitional states.
- When services rely on filesystems, set `x-systemd.device-timeout` or Samba `nofail` as
  shown in `hosts/hoth`.
- Check `journalctl -u <service>` after activating; summarize findings in PRs when
  relevant.

## Git Workflow

- Commit all work directly to `main`.
- Run `git status` before and after formatting to ensure only intended files change.
- Commit messages: `<verb>: <short description>` (e.g., `fix: align samba users`).
- Never commit decrypted secrets or machine-specific cache files.
- Include the relevant build/test command in the PR description.

## Documentation & Comments

- Extend this guide when you discover new host patterns; keep sections concise but
  actionable.
- Only add inline comments for non-obvious hardware quirks or temporary workarounds.
- Update `readme.md` when onboarding steps change; cross-link here as needed.
- Keep `flake.lock` changes scoped to intentional input updates; avoid incidental churn.

## Cursor / Copilot Rules

- No `.cursor/rules` or `.cursorrules` present at this time.
- No `.github/copilot-instructions.md` present; follow this document instead.

## Common Pitfalls

- Forgetting to enable `nix-command flakes` on new hosts stalls rebuilds—mirror existing
  settings.
- Missing `home-manager.backupFileExtension` duplicates dotfiles; keep it consistent
  with flake outputs.
- After updating the `pi-mono` input, run `nix run .#update-pi-coding-agent` to refresh
  the generated model-data tarball and hash before building.
- Darwin hosts using `system.defaults.*` should also set `system.primaryUser` so
  user-scoped defaults apply during activation.
- Samba shares on `hoth` expect matching system users; do not rename without updating
  `services.samba.settings`.
- `immich` service on `nixvm` assumes an external secrets file; never bake credentials
  directly.

## Reference Checklist Before Opening a PR

- [ ] Run `nix fmt` on touched files.
- [ ] Run `nix flake check` (or host-scoped variant) locally.
- [ ] For OS changes, run `*-rebuild test --flake` on a representative host.
- [ ] Verify no unencrypted files under `secrets/` changed.
- [ ] Summarize verification commands in the PR body.
- [ ] Note any required manual steps (e.g., `smbpasswd`) in commit or AGENTS notes.

## Contact & Escalation

- For upstream build regressions, follow [Temporary Rollbacks](#temporary-rollbacks).
- For Determinate Systems installer issues, consult their docs linked in `readme.md`.
- Keep TailScale credentials secure; enabling service on macOS requires admin rights.

## Quick Commands Cheat Sheet

- Apply the active config automatically: `apply` alias → macOS uses
  `sudo darwin-rebuild switch --flake ~/nix-config#$(scutil --get LocalHostName)`, Linux
  uses `nixos-rebuild switch` followed by `home-manager switch`.
- Update inputs: `nix flake update` (run with care, review `flake.lock`).
- Garbage collect build artifacts: `nix-collect-garbage --delete-older-than 7d` (alias
  `garbage`).
- Switch active host automatically on macOS: `drs` alias →
  `sudo darwin-rebuild switch --flake ~/nix-config#$(scutil --get LocalHostName)`.
- Switch active host automatically on NixOS: `nrs` alias →
  `sudo nixos-rebuild switch --flake ~/nix-config#$(hostname)`.
- Upload and prune downloads via Immich CLI: `iud` alias in zsh module.

Keep this handbook close; update it when reality diverges.
