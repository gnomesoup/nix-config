{ pkgs }:

let
  mkScript = import ./temporary-switch-script.nix;
  rebuild = pkgs.writeShellScript "record-switch-arguments" ''
    set -euo pipefail
    test "$PATH" = '${pkgs.coreutils}/bin'
    test "$HOME" = /root
    test "$USER" = root
    test "$LOGNAME" = root
    test "$LC_ALL" = C
    test "$NIX_CONFIG" = 'experimental-features = nix-command flakes'
    test -z "''${NIXOS_NO_CHECK+x}"
    test -z "''${NIXOS_REBUILD_NO_SYSTEMD_RUN+x}"
    test -z "''${CANTONICA_INHERITED_CANARY+x}"
    printf '%s\n' "$@"
  '';
  makeFixture =
    name: timestamp:
    pkgs.writeShellScript name (mkScript {
      dateCommand = pkgs.writeShellScript "${name}-clock" ''
        printf '%s\n' '${timestamp}'
      '';
      rebuildCommand = rebuild;
      envCommand = "${pkgs.coreutils}/bin/env";
      safePath = "${pkgs.coreutils}/bin";
    });
  active = makeFixture "switch-before-expiry" "20261223045959Z";
  expired = makeFixture "switch-at-expiry" "20261223050000Z";
  later = makeFixture "switch-after-expiry" "20261223050001Z";
  badClock = makeFixture "switch-invalid-clock" "invalid";
in
pkgs.runCommand "cantonica-temporary-switch-check" { } ''
  ${active} > actual
  printf '%s\n' switch --no-reexec --refresh \
    --flake github:gnomesoup/nix-config/main#cantonica \
    --no-write-lock-file --max-jobs 1 --cores 2 > expected
  cmp actual expected

  PATH=/untrusted-caller-bin HOME=/home/inigo USER=inigo LOGNAME=inigo \
    NIX_CONFIG='untrusted caller configuration' NIXOS_NO_CHECK=1 \
    NIXOS_REBUILD_NO_SYSTEMD_RUN=1 CANTONICA_INHERITED_CANARY=present \
    ${active} > hostile-environment
  cmp hostile-environment expected

  for script in ${expired} ${later} ${badClock}; do
    status=0
    "$script" > denied 2> error || status=$?
    test "$status" = 77
    test ! -s denied
  done

  status=0
  ${active} --flake attacker-controlled > denied 2> error || status=$?
  test "$status" = 64
  test ! -s denied
  touch $out
''
