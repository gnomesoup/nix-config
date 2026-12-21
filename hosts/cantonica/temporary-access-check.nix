{
  pkgs,
  cantonica,
  revoked,
}:

assert !(pkgs.lib.hasInfix "inigo" revoked.security.sudo.configFile);
assert !revoked.services.openssh.enable;
assert
  !(builtins.elem 22 (revoked.networking.firewall.interfaces.tailscale0.allowedTCPPorts or [ ]));

pkgs.runCommand "cantonica-temporary-access-check" { nativeBuildInputs = [ pkgs.python3 ]; } ''
  ${pkgs.sudo}/sbin/visudo -cf ${cantonica.environment.etc.sudoers.source}
  ${pkgs.sudo}/bin/cvtsudoers -f json ${cantonica.environment.etc.sudoers.source} > enabled.json
  ${pkgs.sudo}/bin/cvtsudoers -f json ${revoked.environment.etc.sudoers.source} > revoked.json
  python ${./temporary-access-test.py}
  touch $out
''
