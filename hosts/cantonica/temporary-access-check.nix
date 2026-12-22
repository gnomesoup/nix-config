{
  pkgs,
  cantonica,
  revoked,
}:

assert !(pkgs.lib.hasInfix "inigo" revoked.security.sudo.configFile);
assert revoked.services.openssh.enable;
assert revoked.services.openssh.settings.AllowUsers == [ "mpfammatter" ];
assert revoked.services.openssh.settings.PermitTTY;
assert revoked.services.openssh.settings.AuthenticationMethods == "publickey";
assert !revoked.services.openssh.settings.PasswordAuthentication;
assert !revoked.services.openssh.settings.KbdInteractiveAuthentication;
assert revoked.services.openssh.settings.PermitRootLogin == "no";
assert revoked.services.openssh.settings.DisableForwarding;
assert !revoked.services.openssh.authorizedKeysInHomedir;
assert
  revoked.users.users.mpfammatter.openssh.authorizedKeys.keys
  == cantonica.users.users.mpfammatter.openssh.authorizedKeys.keys;
assert !(revoked.users.users ? inigo);
assert builtins.elem 22 revoked.networking.firewall.interfaces.tailscale0.allowedTCPPorts;
assert !(builtins.elem 22 revoked.networking.firewall.allowedTCPPorts);

pkgs.runCommand "cantonica-temporary-access-check" { nativeBuildInputs = [ pkgs.python3 ]; } ''
  ${pkgs.sudo}/sbin/visudo -cf ${cantonica.environment.etc.sudoers.source}
  ${pkgs.sudo}/bin/cvtsudoers -f json ${cantonica.environment.etc.sudoers.source} > enabled.json
  ${pkgs.sudo}/bin/cvtsudoers -f json ${revoked.environment.etc.sudoers.source} > revoked.json
  python ${./temporary-access-test.py}
  touch $out
''
