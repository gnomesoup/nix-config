{
  config,
  lib,
  pkgs,
  ...
}:

let
  watch = pkgs.callPackage ./carved-case-watch/package.nix { };
  stateDirectory = "/var/lib/inigo/.hermes/price-watches";
  unitNames = [
    "hermes-agent.service"
    "inigo-carved-case-watch.service"
    "inigo-carved-case-watch.timer"
  ];
  units = pkgs.writeText "inigo-carved-case-watch-units.json" (
    builtins.toJSON (lib.genAttrs unitNames (name: config.systemd.units.${name}.text))
  );
  unitCheck = pkgs.runCommand "inigo-carved-case-watch-unit-check" { } ''
    ${pkgs.python3}/bin/python3 ${./test-carved-case-watch-units.py} < ${units}
    touch "$out"
  '';
in
{
  system.build.inigoCarvedCaseWatch = watch;
  system.build.inigoCarvedCaseWatchUnitCheck = unitCheck;
  system.checks = [ unitCheck ];

  # Reuse the existing baseline and mail configuration without starting Hermes.
  systemd.services.inigo-carved-case-watch = {
    description = "Check Carved for new iPhone 18 Pro cases";
    after = [ "network-online.target" ];
    wants = [ "network-online.target" ];
    environment = {
      HOME = "/var/lib/inigo";
      HERMES_HOME = "/var/lib/inigo/.hermes";
      XDG_CONFIG_HOME = "/var/lib/inigo/.config";
      SSL_CERT_FILE = "${pkgs.cacert}/etc/ssl/certs/ca-bundle.crt";
    };
    path = [
      pkgs.bash
      pkgs.coreutils
    ];
    serviceConfig = {
      Type = "oneshot";
      User = "inigo";
      Group = "inigo";
      ExecStart = lib.getExe watch;
      WorkingDirectory = "/var/lib/inigo";
      Restart = "no";
      TimeoutStartSec = "3min";
      UMask = "0077";
      NoNewPrivileges = true;
      PrivateTmp = true;
      ProtectHome = true;
      ProtectSystem = "strict";
      ReadWritePaths = [ stateDirectory ];
    };
  };

  systemd.timers.inigo-carved-case-watch = {
    description = "Check Carved every fifteen minutes during its weekday window";
    wantedBy = [ "timers.target" ];
    timerConfig = {
      Unit = "inigo-carved-case-watch.service";
      OnCalendar = "Mon..Fri *-*-* 11..14:00/15:00 America/New_York";
      AccuracySec = "1s";
      RandomizedDelaySec = 0;
      # Do not turn missed checks into out-of-window or weekend alerts at boot.
      Persistent = false;
    };
  };
}
