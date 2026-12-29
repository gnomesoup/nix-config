{
  config,
  lib,
  pkgs,
  ...
}:

let
  policy = import ../modules/ferrix-backup-policy.nix;
  secret = name: config.sops.secrets."ferrix-backup/${name}".path;
  cantonicaSecret = name: config.sops.secrets."cantonica-backup/${name}".path;
in
{
  imports = [ ../modules/backups.nix ];

  sops.age.sshKeyPaths = [ "/etc/ssh/ssh_host_ed25519_key" ];
  sops.secrets =
    lib.genAttrs
      (map (name: "ferrix-backup/${name}") [
        "hoth-passphrase"
        "borgbase-passphrase"
      ])
      (name: {
        sopsFile = ../../secrets/ferrix-backups.yaml;
        key = lib.removePrefix "ferrix-backup/" name;
        owner = "root";
        group = "root";
        mode = "0400";
      })
    //
      lib.genAttrs
        (map (name: "cantonica-backup/${name}") [
          "hoth-passphrase"
          "borgbase-passphrase"
          "borgbase-url"
        ])
        (name: {
          sopsFile = ../../secrets/cantonica-backup-repositories.yaml;
          key = lib.removePrefix "cantonica-backup/" name;
          mode = "0400";
        });
  environment.systemPackages = [
    (pkgs.writeShellScriptBin "ferrix-backup-health" ''
      exec /run/current-system/sw/bin/backup-health "$@"
    '')
  ];

  services.managedBackups.repositories = {
    cantonica-hoth = {
      sourceId = "cantonica";
      url = "/mnt/backup2/borg/cantonica";
      passphraseFile = cantonicaSecret "hoth-passphrase";
      localUser = "cantonica-borg";
      requiredMounts."/mnt/backup2" = policy.diskUUID;
      receiver = {
        enable = true;
        name = "cantonica";
        appendOnlyKeys = [ (lib.trim (builtins.readFile ./cantonica-borg-client.pub)) ];
      };
      monitor = true;
      maintenance = true;
    };
    cantonica-borgbase = {
      sourceId = "cantonica";
      urlFile = cantonicaSecret "borgbase-url";
      passphraseFile = cantonicaSecret "borgbase-passphrase";
      sshKeyFile = "/var/lib/managed-backups/identities/cantonica-borgbase-maintenance";
      sshHostname = "cantonica-borgbase";
      generateSSHKey = true;
      knownHostsFile = policy.knownHostsFile;
      monitor = true;
      maintenance = true;
    };
    ferrix-hoth = {
      sourceId = "ferrix";
      url = policy.localRepository;
      passphraseFile = secret "hoth-passphrase";
      localUser = "ferrix-borg";
      requiredMounts."/mnt/backup2" = policy.diskUUID;
      wrapperAliases = [ "ferrix-borg-hoth" ];
      receiver = {
        enable = true;
        name = "ferrix";
        appendOnlyKeys = [ policy.publicKeys.hoth ];
      };
      monitor = true;
      maintenance = true;
    };
    ferrix-borgbase = {
      sourceId = "ferrix";
      url = policy.repositories.borgbase;
      passphraseFile = secret "borgbase-passphrase";
      # Keep the existing Hoth-only private key; never share it through SOPS.
      sshKeyFile = "/var/lib/ferrix-backup/borgbase-maintenance-ssh-key";
      generateSSHKey = true;
      sshHostname = "hlek3m3n.repo.borgbase.com";
      knownHostsFile = policy.knownHostsFile;
      wrapperAliases = [ "ferrix-borg-borgbase" ];
      monitor = true;
      maintenance = true;
    };
  };
  system.build.ferrixBackupMountGuard = config.system.build.managedBackupMountGuards.ferrix-hoth;
  systemd.services.backup-key-ferrix-borgbase.aliases = [ "ferrix-backup-maintenance-key.service" ];
  systemd.services.backup-maintain-ferrix-hoth.aliases = [ "ferrix-backup-maintain-hoth.service" ];
  systemd.services.backup-maintain-ferrix-borgbase.aliases = [
    "ferrix-backup-maintain-borgbase.service"
  ];
  systemd.services.backup-verify-ferrix-hoth.aliases = [ "ferrix-backup-verify-hoth.service" ];
  systemd.services.backup-verify-ferrix-borgbase.aliases = [
    "ferrix-backup-verify-borgbase.service"
  ];
  systemd.services.backup-monitor-ferrix-hoth.aliases = [ "ferrix-backup-monitor-hoth.service" ];
  systemd.services.backup-monitor-ferrix-borgbase.aliases = [
    "ferrix-backup-monitor-borgbase.service"
  ];
}
