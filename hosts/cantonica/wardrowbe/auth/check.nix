# Test-first, isolated evaluation; optionally evaluate the complete host via full-host.nix.
{
  nixpkgs ? (builtins.getFlake (toString ../../../..)).inputs.nixpkgs.outPath,
}:
let
  module = ../../wardrowbe-auth.nix;
  evaluate =
    enabled:
    (import (nixpkgs + "/nixos/lib/eval-config.nix") {
      system = "x86_64-linux";
      modules = [
        ../../wardrowbe-core.nix
        module
        {
          cantonica.wardrowbe.enable = true;
          cantonica.wardrowbe.auth.enable = enabled;
          system.stateVersion = "26.05";
          boot.loader.grub.enable = false;
          fileSystems."/" = {
            device = "none";
            fsType = "tmpfs";
          };
        }
      ];
    }).config;
  c = evaluate true;
  disabled = evaluate false;
  v = c.services.nginx.virtualHosts."cantonica.tailbb897.ts.net";
  s = c.systemd.services;
  has = builtins.elem;
in
assert builtins.pathExists module;
assert !disabled.services.nginx.enable;
assert c.services.authelia.instances.wardrowbe.enable;
assert c.users.users.authelia-wardrowbe.uid != 984;
assert
  c.services.authelia.instances.wardrowbe.settings.server.address == "tcp://127.0.0.1:9091/authelia";
assert c.services.authelia.instances.wardrowbe.settings.ntp.disable_startup_check;
assert has 443 c.networking.firewall.interfaces.tailscale0.allowedTCPPorts;
assert !(has 443 c.networking.firewall.allowedTCPPorts);
assert has "cantonica.tailbb897.ts.net" c.networking.hosts."127.0.0.1";
assert v.onlySSL;
assert builtins.length v.listen == 2;
assert v.locations."^~ /api/v1/".proxyPass == "http://127.0.0.1:18081";
assert v.locations."/".proxyPass == "http://127.0.0.1:18080";
assert has "wardrowbe-secrets.service" s.wardrowbe-auth-header.requires;
assert has "wardrowbe-auth-header.service" s.nginx.requires;
assert has "wardrowbe-tls-bootstrap.service" s.nginx.requires;
assert !(has "nginx.service" s.wardrowbe-tls-renew.requires);
assert !(has "network-online.target" s.authelia-wardrowbe.wants);
assert builtins.all (a: a.assertion) c.assertions;
{
  nginxConfig = c.environment.etc."nginx/nginx.conf".source;
  autheliaSettings = c.services.authelia.instances.wardrowbe.settings;
  passwordCommand = builtins.map (p: p.name) c.environment.systemPackages;
  tlsBootstrap = s.wardrowbe-tls-bootstrap.serviceConfig.ExecStart;
  tlsRenew = s.wardrowbe-tls-renew.serviceConfig.ExecStart;
  nginxCredentials = s.nginx.serviceConfig.LoadCredential;
}
