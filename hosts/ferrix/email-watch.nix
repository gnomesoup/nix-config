{
  config,
  lib,
  pkgs,
  ...
}:

let
  silverbullet = pkgs.callPackage ./silverbullet-cli/package.nix { };
  source = lib.fileset.toSource {
    root = ./email-watch;
    fileset = lib.fileset.fileFilter (file: file.hasExt "py") ./email-watch;
  };
  worker = pkgs.runCommand "inigo-inbox-worker" { } ''
    install -Dm644 ${source}/email-watch.py "$out/libexec/email-watch.py"
    install -Dm644 ${source}/inbox_worker.py "$out/libexec/inbox_worker.py"
    install -Dm644 ${source}/triage.py "$out/libexec/triage.py"
    install -Dm644 ${source}/effects.py "$out/libexec/effects.py"
  '';
  unitCheck = pkgs.runCommand "inigo-email-watch-check" { } ''
    mkdir source
    cp ${source}/*.py source/
    chmod -R u+w source
    export PYTHONDONTWRITEBYTECODE=1
    export PYTHONTZPATH=${pkgs.tzdata}/share/zoneinfo
    export TMPDIR="$PWD/tmp"
    mkdir -p "$TMPDIR"
    ${pkgs.python3}/bin/python3 -B -m unittest discover -s source -p 'test*.py' -v
    touch "$out"
  '';
  inboxService = operation: {
    wants = [ "network-online.target" ];
    after = [ "network-online.target" ];
    environment = {
      HOME = "/var/lib/inigo";
      XDG_CONFIG_HOME = "/var/lib/inigo/.config";
      PYTHONTZPATH = "${pkgs.tzdata}/share/zoneinfo";
      PYTHONDONTWRITEBYTECODE = "1";
      SSL_CERT_FILE = "${pkgs.cacert}/etc/ssl/certs/ca-bundle.crt";
    };
    path = [
      pkgs.bash
      pkgs.coreutils
      pkgs.himalaya
      silverbullet
    ];
    serviceConfig = {
      Type = "oneshot";
      User = "inigo";
      Group = "inigo";
      StateDirectory = "inigo-inbox";
      StateDirectoryMode = "0700";
      UMask = "0077";
      ExecStart = "${lib.getExe pkgs.python3} ${worker}/libexec/inbox_worker.py ${operation}";
      TimeoutStartSec = "12min";
      NoNewPrivileges = true;
      PrivateTmp = true;
      ProtectSystem = "strict";
      ProtectHome = true;
    };
  };
  timer = calendar: {
    wantedBy = [ "timers.target" ];
    timerConfig = {
      OnCalendar = calendar;
      AccuracySec = "1s";
      Persistent = false;
    };
  };
in
{
  services.hermes-agent.hermesHomeFiles = {
    "scripts/email-watch.py" = ./email-watch/email-watch.py;
    "scripts/email_reader.py" = ./email-watch/email_reader.py;
  };

  system.build.inigoEmailWatchCheck = unitCheck;
  system.build.inigoInboxWorker = worker;
  system.checks = [ unitCheck ];

  systemd.services.inigo-inbox = lib.recursiveUpdate (inboxService "poll") {
    description = "Triage new Inigo inbox mail locally";
    serviceConfig.LoadCredential = [
      "silverbullet-api-token:${config.sops.secrets."inigo/silverbullet-api-token".path}"
    ];
  };
  systemd.services.inigo-inbox-digest = lib.recursiveUpdate (inboxService "digest") {
    description = "Send Michael the nightly Inigo inbox digest";
  };
  systemd.timers.inigo-inbox = timer "*-*-* *:00/15:00 America/New_York";
  systemd.timers.inigo-inbox-digest = timer "*-*-* 21:00:00 America/New_York";
}
