{
  pkgs,
  cantonica,
  revoked,
}:

let
  lib = pkgs.lib;
  checkSharedPolicy =
    host:
    host.services.openssh.enable
    && !host.services.openssh.openFirewall
    && !host.services.openssh.authorizedKeysInHomedir
    && host.services.openssh.authorizedKeysFiles == [ "/etc/ssh/authorized_keys.d/%u" ]
    && host.services.openssh.settings.PermitTTY
    && host.services.openssh.settings.AuthenticationMethods == "publickey"
    && !host.services.openssh.settings.PasswordAuthentication
    && !host.services.openssh.settings.KbdInteractiveAuthentication
    && host.services.openssh.settings.PermitRootLogin == "no"
    && host.services.openssh.settings.DisableForwarding
    && host.networking.firewall.enable
    && builtins.elem 22 host.networking.firewall.interfaces.tailscale0.allowedTCPPorts
    && !(builtins.elem 22 host.networking.firewall.allowedTCPPorts)
    && !(lib.hasInfix "inigo" host.security.sudo.configFile);
in
assert checkSharedPolicy cantonica;
assert checkSharedPolicy revoked;
assert
  cantonica.services.openssh.settings.AllowUsers == [
    "mpfammatter"
    "inigo"
  ];
assert revoked.services.openssh.settings.AllowUsers == [ "mpfammatter" ];
assert
  revoked.users.users.mpfammatter.openssh.authorizedKeys.keys
  == cantonica.users.users.mpfammatter.openssh.authorizedKeys.keys;
assert !(revoked.users.users ? inigo);
assert !(revoked.environment.etc ? "ssh/authorized_keys.d/inigo");
assert cantonica.users.users.inigo.extraGroups == [ "systemd-journal" ];
assert cantonica.users.users.inigo.hashedPassword == null;
assert cantonica.users.users.inigo.password == null;
assert builtins.length cantonica.users.users.inigo.openssh.authorizedKeys.keys == 1;
assert lib.hasPrefix ''restrict,from="100.69.193.7" ssh-ed25519 '' (
  builtins.head cantonica.users.users.inigo.openssh.authorizedKeys.keys
);
pkgs.runCommand "cantonica-access-check" { } ''
  ${pkgs.sudo}/sbin/visudo -cf ${cantonica.environment.etc.sudoers.source}
  ${pkgs.sudo}/sbin/visudo -cf ${revoked.environment.etc.sudoers.source}
  ${pkgs.openssh}/bin/ssh-keygen -lf ${cantonica.environment.etc."ssh/authorized_keys.d/inigo".source}
  touch "$out"
''
