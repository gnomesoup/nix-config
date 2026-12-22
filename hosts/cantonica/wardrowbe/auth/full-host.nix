# Extend the real host without editing/importing into any parent-owned file.
let
  root = toString ../../../..;
  flake = builtins.getFlake ("path:" + root);
  c =
    (flake.nixosConfigurations.cantonica.extendModules {
      modules = [
        (flake.outPath + "/hosts/cantonica/wardrowbe-core.nix")
        (flake.outPath + "/hosts/cantonica/wardrowbe-auth.nix")
        {
          cantonica.wardrowbe.enable = true;
          cantonica.wardrowbe.auth.enable = true;
        }
      ];
    }).config;
in
{
  toplevel = c.system.build.toplevel.drvPath;
  nginxConfig = c.environment.etc."nginx/nginx.conf".source;
  assertions = builtins.map (a: a.message) (builtins.filter (a: !a.assertion) c.assertions);
  coreUid = c.users.users.wardrowbe.uid;
  authUid = c.users.users.authelia-wardrowbe.uid;
  globalPorts = c.networking.firewall.allowedTCPPorts;
  tailscalePorts = c.networking.firewall.interfaces.tailscale0.allowedTCPPorts;
}
