{ ... }:

{
  users.users.mpfammatter.openssh.authorizedKeys.keys = [
    "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOu2COveGGxh3FJkx2bWG1VCK5kBPxIwOOb7G6xjcIO8 mpfammatter@exegol.local"
  ];

  networking.firewall.interfaces.tailscale0.allowedTCPPorts = [ 22 ];
  services.openssh = {
    enable = true;
    openFirewall = false;
    # Keep Inigo's expiry/source restrictions authoritative in its managed key file.
    authorizedKeysInHomedir = false;
    settings = {
      AllowUsers = [ "mpfammatter" ];
      AuthenticationMethods = "publickey";
      DisableForwarding = true;
      KbdInteractiveAuthentication = false;
      PasswordAuthentication = false;
      PermitRootLogin = "no";
      PermitTTY = true;
    };
  };
}
