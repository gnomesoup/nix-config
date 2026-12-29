{
  config,
  lib,
  pkgs,
  ...
}:
let
  auth = "/var/lib/authelia-wardrowbe";
  state = "/var/lib/wardrowbe";
  secret = name: config.sops.secrets."cantonica-backup/${name}".path;
  policy = import ../modules/ferrix-backup-policy.nix;
  podman = "${lib.getExe pkgs.podman} --remote --url unix:///run/podman/podman.sock";
  prepare = pkgs.writeShellScript "prepare-cantonica-backup" ''
    set -euo pipefail
    umask 077
    dir="$BACKUP_STAGING_DIRECTORY/exports"
    partial="$dir/wardrowbe.pgdump.partial"
    trap 'rm -f -- "$partial"' EXIT
    ${podman} exec --user postgres wardrowbe-postgres sh -ec '
      export PGPASSWORD="$POSTGRES_PASSWORD"
      exec pg_dump --no-password --host=127.0.0.1 --format=custom --username=wardrobe --dbname=wardrobe
    ' > "$partial"
    test -s "$partial"
    ${podman} exec --interactive --user postgres wardrowbe-postgres \
      pg_restore --exit-on-error --file=/dev/null < "$partial"
    mv -- "$partial" "$dir/wardrowbe.pgdump"
  '';
in
{
  imports = [
    ../modules/backup-ssh-trust.nix
    ../modules/backups.nix
  ];
  sops.age.sshKeyPaths = [ "/etc/ssh/ssh_host_ed25519_key" ];
  sops.secrets =
    lib.genAttrs
      (map (name: "cantonica-backup/${name}") [
        "hoth-passphrase"
        "borgbase-passphrase"
        "borgbase-url"
        "hoth-ssh-key"
        "borgbase-ssh-key"
      ])
      (name: {
        key = lib.removePrefix "cantonica-backup/" name;
        mode = "0400";
        sopsFile =
          if lib.hasSuffix "-ssh-key" name then
            ../../secrets/cantonica-backup-client.yaml
          else
            ../../secrets/cantonica-backup-repositories.yaml;
      })
    // lib.genAttrs [ "cantonica-backup/smtp-username" "cantonica-backup/smtp-password" ] (name: {
      key = lib.removePrefix "cantonica-backup/" name;
      sopsFile = ../../secrets/cantonica-backup-smtp.yaml;
      owner = "root";
      group = "root";
      mode = "0400";
    });

  services.managedBackups = {
    enable = true;
    notifications = {
      usernameFile = secret "smtp-username";
      passwordFile = secret "smtp-password";
    };
    repositories = {
      cantonica-hoth = {
        sourceId = "cantonica";
        url = "ssh://cantonica-borg@hoth.tailbb897.ts.net/./.";
        passphraseFile = secret "hoth-passphrase";
        sshKeyFile = secret "hoth-ssh-key";
        sshHostname = "hoth.tailbb897.ts.net";
        knownHostsFile = policy.knownHostsFile;
      };
      cantonica-borgbase = {
        sourceId = "cantonica";
        urlFile = secret "borgbase-url";
        passphraseFile = secret "borgbase-passphrase";
        sshKeyFile = secret "borgbase-ssh-key";
        sshHostname = "cantonica-borgbase";
        knownHostsFile = policy.knownHostsFile;
      };
    };
    jobs.cantonica = {
      sourceId = "cantonica";
      paths = [
        "${state}/uploads"
        "${state}/secrets"
        "${state}/auth"
        auth
      ];
      requiredMounts."/" = lib.removePrefix "/dev/disk/by-uuid/" config.fileSystems."/".device;
      sqliteRoots = [ auth ];
      requiredSqliteFiles = [ "${auth}/db.sqlite3" ];
      excludes = [ "sh:var/lib/authelia-wardrowbe/db.sqlite3*" ];
      readWritePaths = [ auth ];
      requiredServices = [
        "authelia-wardrowbe.service"
        "podman-wardrowbe-postgres.service"
        "podman.socket"
      ];
      prepareCommand = "${prepare}";
      destinations = {
        hoth = {
          repository = "cantonica-hoth";
          schedule = "*-*-* 04:00:00";
        };
        borgbase = {
          repository = "cantonica-borgbase";
          schedule = "*-*-* 05:00:00";
        };
      };
    };
  };
}
