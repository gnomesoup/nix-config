{
  config,
  lib,
  pkgs,
  ...
}:

let
  switchHelper = pkgs.writeShellScriptBin "cantonica-switch" (
    import ./temporary-switch-script.nix {
      dateCommand = "${pkgs.coreutils}/bin/date";
      envCommand = "${pkgs.coreutils}/bin/env";
      rebuildCommand = "${pkgs.nixos-rebuild}/bin/nixos-rebuild";
      safePath = lib.makeBinPath [
        pkgs.bash
        pkgs.coreutils
        pkgs.findutils
        pkgs.git
        pkgs.gnugrep
        pkgs.gnused
        pkgs.gnutar
        pkgs.gzip
        pkgs.nix
        pkgs.openssh
        pkgs.systemd
        pkgs.util-linux
      ];
    }
  );
in

{
  options.cantonica.temporaryInigoAccess.enable = lib.mkEnableOption "temporary Tailscale-only SSH access for Inigo";

  config = lib.mkIf config.cantonica.temporaryInigoAccess.enable {
    environment.systemPackages = [ switchHelper ];
    security.sudo.extraRules = [
      {
        users = [ "inigo" ];
        runAs = "root";
        commands = [
          {
            command = ''${switchHelper}/bin/cantonica-switch ""'';
            options = [ "NOPASSWD" ];
          }
        ];
      }
    ];

    # The private key remains only on Inigo's host. Expiry is checked by sshd
    # on new authentication; it does not terminate an already-open session.
    users.users.inigo = {
      isNormalUser = true;
      description = "Temporary Cantonica diagnostics";
      extraGroups = [ "systemd-journal" ];
      openssh.authorizedKeys.keys = [
        "restrict,from=\"100.69.193.7\",expiry-time=\"20261223050000Z\" ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIMq7u2B8gMkOt9e0ke/+d7+bRA7caXLgIHyAounSA+8s inigo-cantonica-temporary"
      ];
    };

    networking.firewall.interfaces.tailscale0.allowedTCPPorts = [ 22 ];
    services.openssh = {
      enable = true;
      openFirewall = false;
      # An unrestricted key in the user's home must not bypass key expiry.
      authorizedKeysInHomedir = false;
      settings = {
        AllowUsers = [ "inigo" ];
        AuthenticationMethods = "publickey";
        DisableForwarding = true;
        KbdInteractiveAuthentication = false;
        PasswordAuthentication = false;
        PermitRootLogin = "no";
      };
    };
  };
}
