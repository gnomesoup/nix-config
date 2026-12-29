# Test-first, isolated evaluation; optionally evaluate the complete host via full-host.nix.
{
  nixpkgs ? (builtins.getFlake (toString ../../../..)).inputs.nixpkgs.outPath,
}:
let
  module = ../../wardrowbe-auth.nix;
  lib = import (nixpkgs + "/lib");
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
  public = c.services.nginx.virtualHosts."wardrobe.mmjo.com";
  mobile = c.services.nginx.virtualHosts."wardrobe-api.mmjo.com";
  oidc = c.services.authelia.instances.wardrowbe.settings.identity_providers.oidc;
  client = builtins.head oidc.clients;
  containers = c.virtualisation.oci-containers.containers;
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
assert public.onlySSL;
assert mobile.onlySSL;
assert mobile.locations."/".return == "404";
assert mobile.locations."^~ /api/v1/".proxyPass == "http://127.0.0.1:18081";
assert lib.hasInfix ''proxy_set_header X-Forward-Auth-Secret "";''
  mobile.locations."^~ /api/v1/".extraConfig;
assert !(lib.hasInfix "auth_request" mobile.locations."^~ /api/v1/".extraConfig);
assert
  containers.wardrowbe-backend.environment.OIDC_ISSUER_URL == "https://wardrobe.mmjo.com/authelia";
assert containers.wardrowbe-backend.environment.OIDC_CLIENT_ID == client.client_id;
assert has "--no-access-log" containers.wardrowbe-backend.cmd;
assert client.public && client.require_pkce && client.pkce_challenge_method == "S256";
assert client.token_endpoint_auth_method == "none";
assert client.redirect_uris == [ "https://wardrobe-api.mmjo.com/api/v1/auth/mobile-callback" ];
assert client.authorization_policy == "wardrowbe";
assert oidc.authorization_policies.wardrowbe.default_policy == "deny";
assert public.locations."/".proxyPass == "http://127.0.0.1:18082";
assert
  containers.wardrowbe-frontend.environment.NEXTAUTH_URL == "https://cantonica.tailbb897.ts.net";
assert containers.wardrowbe-frontend-public.environment.NEXTAUTH_URL == "https://wardrobe.mmjo.com";
assert containers.wardrowbe-frontend-public.ports == [ "127.0.0.1:18082:3000" ];
assert containers.wardrowbe-frontend-public.image == containers.wardrowbe-frontend.image;
assert
  containers.wardrowbe-frontend-public.environmentFiles
  == containers.wardrowbe-frontend.environmentFiles;
assert
  containers.wardrowbe-frontend-public.extraOptions == containers.wardrowbe-frontend.extraOptions;
assert !(disabled.virtualisation.oci-containers.containers ? wardrowbe-frontend-public);
assert !(has "network-online.target" s.podman-wardrowbe-frontend-public.wants);
assert has "wardrowbe-network.service" s.podman-wardrowbe-frontend-public.after;
assert has "wardrowbe-secrets.service" s.podman-wardrowbe-frontend-public.requires;
assert has "podman-wardrowbe-backend.service" s.podman-wardrowbe-frontend-public.after;
assert
  containers.wardrowbe-frontend.environment.FORWARD_AUTH_LOGOUT_URL
  == "https://cantonica.tailbb897.ts.net/authelia/logout?rd=https%3A%2F%2Fcantonica.tailbb897.ts.net%2Flogin%3FloggedOut%3D1";
assert
  containers.wardrowbe-frontend-public.environment.FORWARD_AUTH_LOGOUT_URL
  == "https://wardrobe.mmjo.com/authelia/logout?rd=https%3A%2F%2Fwardrobe.mmjo.com%2Flogin%3FloggedOut%3D1";
assert builtins.all
  (
    domain:
    let
      vhost = c.services.nginx.virtualHosts.${domain};
    in
    lib.hasInfix "proxy_set_header Host ${domain};" vhost.locations."/".extraConfig
    &&
      lib.hasInfix "proxy_set_header X-Original-URL https://${domain}$request_uri;"
        vhost.locations."= /internal/authelia/authz".extraConfig
  )
  [
    "cantonica.tailbb897.ts.net"
    "wardrobe.mmjo.com"
  ];
assert public.sslCertificate == v.sslCertificate;
assert public.sslCertificateKey == v.sslCertificateKey;
assert public.locations."^~ /api/v1/".proxyPass == "http://127.0.0.1:18081";
assert !(has "wardrobe.mmjo.com" c.networking.hosts."127.0.0.1");
assert
  builtins.map (
    cookie: cookie.domain
  ) c.services.authelia.instances.wardrowbe.settings.session.cookies == [
    "cantonica.tailbb897.ts.net"
    "wardrobe.mmjo.com"
  ];
assert has "wardrowbe-secrets.service" s.wardrowbe-auth-header.requires;
assert has "wardrowbe-auth-header.service" s.nginx.requires;
assert has "wardrowbe-tls-bootstrap.service" s.nginx.requires;
assert !(has "nginx.service" s.wardrowbe-tls-renew.requires);
assert !(has "network-online.target" s.authelia-wardrowbe.wants);
assert
  let
    redis = c.services.redis.servers.wardrowbe-sessions;
    session = c.services.authelia.instances.wardrowbe.settings.session;
  in
  session.remember_me == "185d"
  && session.redis.host == "/run/redis-wardrowbe-sessions/redis.sock"
  && redis.port == 0
  && redis.unixSocketPerm == 660
  && redis.group == s.authelia-wardrowbe.serviceConfig.Group
  && !redis.openFirewall
  && redis.appendOnly
  && has "redis-wardrowbe-sessions.service" s.authelia-wardrowbe.after
  && has "redis-wardrowbe-sessions.service" s.authelia-wardrowbe.requires;
assert builtins.all (a: a.assertion) c.assertions;
{
  nginxConfig = c.environment.etc."nginx/nginx.conf".source;
  autheliaSettings = c.services.authelia.instances.wardrowbe.settings;
  passwordCommand = builtins.map (p: p.name) c.environment.systemPackages;
  tlsBootstrap = s.wardrowbe-tls-bootstrap.serviceConfig.ExecStart;
  tlsRenew = s.wardrowbe-tls-renew.serviceConfig.ExecStart;
  nginxCredentials = s.nginx.serviceConfig.LoadCredential;
}
