{
  config,
  lib,
  pkgs,
  ...
}:
let
  cfg = config.cantonica.wardrowbe.auth;
  host = "cantonica.tailbb897.ts.net";
  publicHost = "wardrobe.mmjo.com";
  mobileHost = "wardrobe-api.mmjo.com";
  mobileClient = "wardrowbe-ios";
  oidcDirectory = "/var/lib/wardrowbe/auth/oidc";
  hosts = [
    host
    publicHost
  ];
  origin = "https://${host}";
  localFrontend = config.virtualisation.oci-containers.containers.wardrowbe-frontend;
  logoutUrl =
    host: "https://${host}/authelia/logout?rd=https%3A%2F%2F${host}%2Flogin%3FloggedOut%3D1";
  python = pkgs.python3.withPackages (ps: [
    ps.argon2-cffi
    ps.cryptography
  ]);
  helperDirectory = ./wardrowbe/auth;
  helper = "${python}/bin/python3 ${helperDirectory}/auth.py";
  tlsHelper = "${python}/bin/python3 ${helperDirectory}/tls.py";
  tlsArguments = "--tailscale ${pkgs.tailscale}/bin/tailscale --systemctl ${pkgs.systemd}/bin/systemctl";
  passwordCommand = pkgs.writeShellApplication {
    name = "wardrowbe-password";
    text = ''
      usage() {
        echo 'Usage: sudo wardrowbe-password USERNAME | --add USERNAME --email EMAIL | --set-email USERNAME --email EMAIL' >&2
        exit 1
      }
      case "$#" in
        1) case "$1" in --*) usage ;; esac ;;
        4) if { [ "$1" != --add ] && [ "$1" != --set-email ]; } || [ "$3" != --email ]; then usage; fi ;;
        *) usage ;;
      esac
      if [ "$1" = --add ]; then
        ${helper} password "$@"
        exec ${pkgs.systemd}/bin/systemctl start authelia-wardrowbe.service
      fi
      exec ${helper} password "$@"
    '';
  };
  proxyHeaders = host: ''
    proxy_set_header Host ${host};
    proxy_set_header X-Forwarded-Host ${host};
    proxy_set_header X-Forwarded-Proto https;
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_set_header X-Real-IP $remote_addr;
  '';
  authenticated = host: ''
    auth_request /internal/authelia/authz;
    auth_request_set $auth_user $upstream_http_remote_user;
    auth_request_set $auth_email $upstream_http_remote_email;
    auth_request_set $auth_name $upstream_http_remote_name;
    auth_request_set $auth_redirect $upstream_http_location;
    error_page 401 =302 $auth_redirect;
    proxy_set_header Remote-User $auth_user;
    proxy_set_header Remote-Email $auth_email;
    proxy_set_header Remote-Name $auth_name;
    proxy_set_header Remote-Groups "";
    include /run/credentials/nginx.service/wardrowbe-header.conf;
    ${proxyHeaders host}
  '';
  stripIdentity = ''
    proxy_set_header Remote-User "";
    proxy_set_header Remote-Email "";
    proxy_set_header Remote-Name "";
    proxy_set_header Remote-Groups "";
    proxy_set_header X-Forward-Auth-Secret "";
  '';
  hardened = {
    Type = "oneshot";
    User = "root";
    UMask = "0077";
    NoNewPrivileges = true;
    ProtectSystem = "strict";
    ProtectHome = true;
    PrivateTmp = true;
  };
in
{
  options.cantonica.wardrowbe.auth.enable =
    lib.mkEnableOption "local Wardrowbe password login, HTTPS and private Tailnet proxy";

  config = lib.mkIf cfg.enable {
    assertions = [
      {
        assertion = config.cantonica.wardrowbe.enable;
        message = "Wardrowbe auth requires cantonica.wardrowbe.enable.";
      }
      {
        assertion =
          config.networking.firewall.enable
          && !(builtins.elem 443 config.networking.firewall.allowedTCPPorts)
          && !(builtins.any (
            r: r.from <= 443 && r.to >= 443
          ) config.networking.firewall.allowedTCPPortRanges);
        message = "Wardrowbe HTTPS must be firewall-restricted to tailscale0, never globally opened.";
      }
    ];
    environment.systemPackages = [ passwordCommand ];
    networking.hosts."127.0.0.1" = [ host ];
    networking.firewall.interfaces.tailscale0.allowedTCPPorts = [ 443 ];

    systemd.tmpfiles.rules = [
      "d /var/lib/wardrowbe/auth 0700 root root -"
      "d /var/lib/wardrowbe/tls 0700 root root -"
      "d /var/lib/authelia-wardrowbe 0700 authelia-wardrowbe authelia-wardrowbe -"
      "d /run/wardrowbe-tls 0750 root nginx -"
    ];

    services.authelia.instances.wardrowbe = {
      enable = true;
      secrets = {
        jwtSecretFile = "/var/lib/wardrowbe/auth/jwt";
        storageEncryptionKeyFile = "/var/lib/wardrowbe/auth/storage";
        sessionSecretFile = "/var/lib/wardrowbe/auth/session";
        oidcHmacSecretFile = "${oidcDirectory}/hmac";
        oidcIssuerPrivateKeyFile = "${oidcDirectory}/signing-key.pem";
      };
      settings = {
        log.level = "warn";
        server = {
          address = "tcp://127.0.0.1:9091/authelia";
          endpoints.authz.auth-request = {
            implementation = "AuthRequest";
            authn_strategies = [ { name = "CookieSession"; } ];
          };
        };
        authentication_backend = {
          password_reset.disable = true;
          file = {
            path = "/var/lib/authelia-wardrowbe/users.yml";
            watch = true;
          };
        };
        access_control = {
          default_policy = "deny";
          rules = [
            {
              domain = hosts;
              subject = "group:wardrowbe";
              policy = "one_factor";
            }
          ];
        };
        session.remember_me = "185d";
        session.redis.host = config.services.redis.servers.wardrowbe-sessions.unixSocket;
        session.cookies = map (
          host:
          let
            origin = "https://${host}";
          in
          {
            domain = host;
            authelia_url = "${origin}/authelia/";
            default_redirection_url = "${origin}/";
            name = "wardrowbe_auth";
            same_site = "lax";
          }
        ) hosts;
        storage.local.path = "/var/lib/authelia-wardrowbe/db.sqlite3";
        identity_providers.oidc = {
          authorization_policies.wardrowbe = {
            default_policy = "deny";
            rules = [
              {
                subject = "group:wardrowbe";
                policy = "one_factor";
              }
            ];
          };
          claims_policies.wardrowbe.id_token = [
            "email"
            "email_verified"
            "name"
          ];
          clients = [
            {
              client_id = mobileClient;
              client_name = "Wardrowbe Mobile";
              public = true;
              authorization_policy = "wardrowbe";
              claims_policy = "wardrowbe";
              require_pkce = true;
              pkce_challenge_method = "S256";
              token_endpoint_auth_method = "none";
              redirect_uris = [ "https://${mobileHost}/api/v1/auth/mobile-callback" ];
              scopes = [
                "openid"
                "email"
                "profile"
                "offline_access"
              ];
              grant_types = [
                "authorization_code"
                "refresh_token"
              ];
              response_types = [ "code" ];
            }
          ];
        };
        notifier.filesystem.filename = "/var/lib/authelia-wardrowbe/notifications.txt";
        ntp.disable_startup_check = true;
      };
    };

    # Keep browser sessions separate from Wardrowbe's job queue. Only the
    # Authelia group can reach this socket; neither TCP nor the firewall opens.
    services.redis.servers.wardrowbe-sessions = {
      enable = true;
      port = 0;
      group = "authelia-wardrowbe";
      appendOnly = true;
      appendFsync = "everysec";
    };

    virtualisation.oci-containers.containers = {
      wardrowbe-backend.environment = {
        OIDC_ISSUER_URL = "https://${publicHost}/authelia";
        OIDC_CLIENT_ID = mobileClient;
      };
      wardrowbe-frontend.environment = {
        APP_URL = origin;
        FORWARD_AUTH_LOGOUT_URL = logoutUrl host;
      };
      # NextAuth requires one canonical origin per process. Keep the local
      # frontend unchanged so login/logout never need public DNS or Kamino.
      wardrowbe-frontend-public = {
        inherit (localFrontend)
          image
          pull
          extraOptions
          environmentFiles
          ;
        ports = [ "127.0.0.1:18082:3000" ];
        environment = localFrontend.environment // {
          APP_URL = "https://${publicHost}";
          NEXTAUTH_URL = "https://${publicHost}";
          FORWARD_AUTH_LOGOUT_URL = logoutUrl publicHost;
        };
        dependsOn = [ "wardrowbe-backend" ];
      };
    };

    services.nginx = {
      enable = true;
      virtualHosts =
        let
          browserHosts = lib.genAttrs hosts (
            host:
            let
              origin = "https://${host}";
            in
            {
              onlySSL = true;
              listen = [
                {
                  addr = "0.0.0.0";
                  port = 443;
                  ssl = true;
                }
                {
                  addr = "[::]";
                  port = 443;
                  ssl = true;
                }
              ];
              # Runtime copies are readable only by nginx; root's authoritative key
              # remains 0600. Unlike LoadCredential copies these can refresh on reload.
              sslCertificate = "/run/wardrowbe-tls/cert.pem";
              sslCertificateKey = "/run/wardrowbe-tls/key.pem";
              extraConfig = ''
                client_max_body_size 20m;
                # Only Kamino may supply the client address through Traefik. Other
                # Tailnet peers cannot spoof it by sending X-Forwarded-For themselves.
                set_real_ip_from 100.78.62.127;
                set_real_ip_from fd7a:115c:a1e0::4d01:3e83;
                real_ip_header X-Forwarded-For;
                real_ip_recursive off;
              '';
              locations = {
                "= /authelia".return = "301 /authelia/";
                "^~ /authelia/" = {
                  proxyPass = "http://127.0.0.1:9091";
                  extraConfig = ''
                    ${proxyHeaders host}
                    proxy_set_header Remote-User "";
                    proxy_set_header Remote-Email "";
                    proxy_set_header Remote-Name "";
                    proxy_set_header Remote-Groups "";
                    proxy_set_header X-Forward-Auth-Secret "";
                  '';
                };
                "= /internal/authelia/authz".extraConfig = ''
                  internal;
                  proxy_pass http://127.0.0.1:9091/authelia/api/authz/auth-request;
                  proxy_pass_request_body off;
                  proxy_set_header Content-Length "";
                  proxy_set_header X-Original-Method $request_method;
                  proxy_set_header X-Original-URL ${origin}$request_uri;
                  proxy_set_header X-Forwarded-For $remote_addr;
                  proxy_set_header Cookie $http_cookie;
                  proxy_set_header Authorization "";
                '';
                "/" = {
                  proxyPass = "http://127.0.0.1:${if host == publicHost then "18082" else "18080"}";
                  extraConfig = authenticated host;
                };
                "^~ /api/v1/" = {
                  proxyPass = "http://127.0.0.1:18081";
                  extraConfig = authenticated host + "proxy_read_timeout 600s;";
                };
              };
            }
          );
        in
        browserHosts
        // {
          ${mobileHost} = {
            inherit (browserHosts.${publicHost})
              onlySSL
              listen
              sslCertificate
              sslCertificateKey
              extraConfig
              ;
            locations = {
              "/".return = "404";
              "^~ /api/v1/" = {
                proxyPass = "http://127.0.0.1:18081";
                extraConfig = ''
                  ${proxyHeaders mobileHost}
                  ${stripIdentity}
                  proxy_read_timeout 600s;
                  access_log off;
                '';
              };
            };
          };
        };
    };

    systemd.services = {
      podman-wardrowbe-frontend-public = {
        requires = [
          "wardrowbe-secrets.service"
          "wardrowbe-network.service"
        ];
        wants = lib.mkForce [ ];
        after = lib.mkForce [
          "wardrowbe-secrets.service"
          "wardrowbe-network.service"
          "podman-wardrowbe-backend.service"
        ];
        serviceConfig.RestartSec = "5s";
      };
      wardrowbe-auth-bootstrap = {
        description = "Initialize persistent local Wardrowbe auth without usable default password";
        requires = [
          "wardrowbe-secrets.service"
          "systemd-tmpfiles-setup.service"
        ];
        after = [
          "wardrowbe-secrets.service"
          "systemd-tmpfiles-setup.service"
        ];
        serviceConfig = hardened // {
          RemainAfterExit = true;
          ExecStart = [
            "${helper} bootstrap"
            "${helper} bootstrap-oidc"
          ];
          ReadWritePaths = [
            "/var/lib/wardrowbe/auth"
            "/var/lib/authelia-wardrowbe"
          ];
        };
      };
      wardrowbe-auth-header = {
        description = "Render the existing Wardrowbe ForwardAuth secret at runtime";
        requires = [ "wardrowbe-secrets.service" ];
        after = [ "wardrowbe-secrets.service" ];
        serviceConfig = hardened // {
          RemainAfterExit = true;
          ExecStart = "${helper} render-header";
          RuntimeDirectory = "wardrowbe-nginx";
          RuntimeDirectoryMode = "0700";
          ReadWritePaths = [
            "/run/wardrowbe-nginx"
            "/var/lib/wardrowbe/secrets/state.json"
          ];
        };
      };
      authelia-wardrowbe = {
        requires = [
          "wardrowbe-auth-bootstrap.service"
          "redis-wardrowbe-sessions.service"
        ];
        # Filesystem notifier and local file auth need no network-online target.
        wants = lib.mkForce [ ];
        after = lib.mkForce [
          "wardrowbe-auth-bootstrap.service"
          "redis-wardrowbe-sessions.service"
        ];
        # Authelia's file provider will not start with zero users.
        serviceConfig.ExecCondition = "${helper} has-users";
      };
      nginx = {
        requires = [
          "wardrowbe-auth-header.service"
          "wardrowbe-tls-bootstrap.service"
          "authelia-wardrowbe.service"
        ];
        after = [
          "wardrowbe-auth-header.service"
          "wardrowbe-tls-bootstrap.service"
          "authelia-wardrowbe.service"
        ];
        serviceConfig.LoadCredential = [ "wardrowbe-header.conf:/run/wardrowbe-nginx/forward-header.conf" ];
      };
      wardrowbe-tls-bootstrap = {
        description = "Use cached valid Wardrowbe TLS without requiring connectivity";
        requires = [ "systemd-tmpfiles-setup.service" ];
        wants = [ "tailscaled.service" ];
        after = [
          "systemd-tmpfiles-setup.service"
          "tailscaled.service"
        ];
        serviceConfig = hardened // {
          RemainAfterExit = true;
          ExecStart = "${tlsHelper} bootstrap ${tlsArguments}";
          ReadWritePaths = [
            "/var/lib/wardrowbe/tls"
            "/run/wardrowbe-tls"
          ];
          TimeoutStartSec = 110;
        };
      };
      wardrowbe-tls-renew = {
        description = "Best-effort Wardrowbe certificate renewal; reload active nginx only";
        after = [
          "tailscaled.service"
          "systemd-tmpfiles-setup.service"
        ];
        serviceConfig = hardened // {
          ExecStart = "${tlsHelper} renew ${tlsArguments}";
          ReadWritePaths = [
            "/var/lib/wardrowbe/tls"
            "/run/wardrowbe-tls"
          ];
          TimeoutStartSec = 110;
        };
      };
    };
    systemd.timers.wardrowbe-tls-renew = {
      wantedBy = [ "timers.target" ];
      timerConfig = {
        OnBootSec = "15min";
        OnCalendar = "daily";
        RandomizedDelaySec = "1h";
        Persistent = true;
      };
    };
  };
}
