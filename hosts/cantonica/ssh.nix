{ config, lib, ... }:

{
  options.cantonica.inigoSsh.enable = lib.mkEnableOption "unprivileged Inigo SSH on Cantonica";

  config = {
    users.users.mpfammatter.openssh.authorizedKeys.keys = [
      "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOu2COveGGxh3FJkx2bWG1VCK5kBPxIwOOb7G6xjcIO8 mpfammatter@exegol.local"
    ];

    users.users.inigo = lib.mkIf config.cantonica.inigoSsh.enable {
      isNormalUser = true;
      description = "Inigo diagnostics";
      extraGroups = [ "systemd-journal" ];
      openssh.authorizedKeys.keys = [
        ''restrict,from="100.69.193.7" ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIPi5j000CcZPkTrLLvCUpIJXR1XzzprNa/i8aBUubp7A inigo-cantonica''
      ];
    };

    networking.firewall.interfaces.tailscale0.allowedTCPPorts = [ 22 ];
    services.openssh = {
      enable = true;
      openFirewall = false;
      # Keep the restricted, root-managed key authoritative.
      authorizedKeysInHomedir = false;
      settings = {
        AllowUsers = [ "mpfammatter" ] ++ lib.optional config.cantonica.inigoSsh.enable "inigo";
        AuthenticationMethods = "publickey";
        DisableForwarding = true;
        KbdInteractiveAuthentication = false;
        PasswordAuthentication = false;
        PermitRootLogin = "no";
        PermitTTY = true;
      };
    };
  };
}
