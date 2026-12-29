# Standalone evaluation against this repository's pinned nixpkgs, no activation.
{
  nixpkgs ? (builtins.getFlake (toString ../../../..)).inputs.nixpkgs.outPath,
}:
let
  lib = import (nixpkgs + "/lib");
  evaluate =
    enabled:
    (import (nixpkgs + "/nixos/lib/eval-config.nix") {
      system = "x86_64-linux";
      modules = [
        ../../wardrowbe-core.nix
        ({ ... }: {
          cantonica.wardrowbe = lib.optionalAttrs (enabled != null) { enable = enabled; };
          system.stateVersion = "26.05";
          boot.loader.grub.enable = false;
          fileSystems."/" = {
            device = "none";
            fsType = "tmpfs";
          };
        })
      ];
    }).config;
  cfg = evaluate true;
  disabled = evaluate null;
  containers = cfg.virtualisation.oci-containers.containers;
  names = [
    "wardrowbe-backend"
    "wardrowbe-frontend"
    "wardrowbe-image-worker"
    "wardrowbe-postgres"
    "wardrowbe-redis"
    "wardrowbe-worker"
  ];
  appNames = [
    "backend"
    "worker"
    "image-worker"
  ];
  service = n: cfg.systemd.services."podman-wardrowbe-${n}";
  all = builtins.all;
  contains = builtins.elem;
in
assert disabled.cantonica.wardrowbe.enable == false;
assert !(disabled.systemd.services ? wardrowbe-secrets);
assert cfg.virtualisation.oci-containers.backend == "podman";
assert builtins.attrNames containers == names;
assert all (c: builtins.match ".*@sha256:[0-9a-f]{64}" c.image != null && c.pull == "missing") (
  builtins.attrValues containers
);
assert containers.wardrowbe-postgres.ports == [ ] && containers.wardrowbe-redis.ports == [ ];
assert contains "d /var/lib/wardrowbe 0700 root root -" cfg.systemd.tmpfiles.rules;
assert all
  (name: contains "d /var/lib/wardrowbe/${name} 0700 :root :root -" cfg.systemd.tmpfiles.rules)
  [
    "postgres"
    "redis"
  ];
assert containers.wardrowbe-backend.ports == [ "127.0.0.1:18081:8000" ];
assert containers.wardrowbe-frontend.ports == [ "127.0.0.1:18080:3000" ];
assert all (
  c:
  contains "--network=wardrowbe" c.extraOptions
  && !(contains "--privileged" c.extraOptions)
  && !c.privileged
  && c.devices == [ ]
  && all (v: !(lib.hasInfix "docker.sock" v) && !(lib.hasInfix "podman.sock" v)) c.volumes
  && all (
    flag:
    lib.hasPrefix "--network=" flag
    || lib.hasPrefix "--memory=" flag
    || lib.hasPrefix "--memory-swap=" flag
    || lib.hasPrefix "--cpus=" flag
    || lib.hasPrefix "--pids-limit=" flag
  ) c.extraOptions
  && c.user == null
  && c.entrypoint == null
) (builtins.attrValues containers);
assert all (
  n:
  contains "wardrowbe-migrate.service" (service n).requires
  && contains "wardrowbe-migrate.service" (service n).after
) appNames;
assert all
  (
    n:
    contains "wardrowbe-secrets.service" (service n).requires
    && contains "wardrowbe-network.service" (service n).after
    && !(contains "network-online.target" (service n).after)
    && !(contains "network-online.target" (service n).wants)
  )
  [
    "postgres"
    "redis"
    "backend"
    "frontend"
    "worker"
    "image-worker"
  ];
assert all (
  n:
  let
    c = containers."wardrowbe-${n}";
  in
  c.environment.DEBUG == "false"
  && c.environment.APP_URL == "https://wardrobe.mmjo.com"
  &&
    builtins.fromJSON c.environment.CORS_ORIGINS == [
      "https://wardrobe.mmjo.com"
      "https://cantonica.tailbb897.ts.net"
    ]
  && c.environment.PUID == "984"
  && c.environment.PGID == "984"
  && c.environment.AI_BASE_URL == "http://ksp-d050:8444/v1"
  && c.environment.AI_REASONING_EFFORT == "none"
  && c.environment.AI_TAGGING_CONCURRENCY == "1"
  && c.environment.IMAGE_WORKER_CONCURRENCY == "1"
  && c.environmentFiles == [ "/var/lib/wardrowbe/secrets/backend.env" ]
  && contains "/var/lib/wardrowbe/uploads:/data/uploads" c.volumes
) appNames;
assert containers.wardrowbe-image-worker.environment.BG_REMOVAL_MODEL == "u2netp";
assert !(containers.wardrowbe-worker.environment ? BG_REMOVAL_MODEL);
assert contains "--memory=1280m" containers.wardrowbe-image-worker.extraOptions;
assert contains "--memory-swap=1280m" containers.wardrowbe-image-worker.extraOptions;
assert containers.wardrowbe-image-worker.environment.REMBG_HOME == "/opt/wardrowbe-rembg";
assert builtins.any (lib.hasSuffix ":/opt/wardrowbe-rembg/models/u2netp/u2netp.onnx:ro")
  containers.wardrowbe-image-worker.volumes;
assert containers.wardrowbe-frontend.environment.DEV_MODE == "false";
assert containers.wardrowbe-frontend.environment.BACKEND_URL == "http://wardrowbe-backend:8000";
assert cfg.systemd.services.wardrowbe-migrate.serviceConfig.Type == "oneshot";
assert cfg.systemd.services.wardrowbe-secrets.serviceConfig.UMask == "0077";
assert
  cfg.systemd.services.wardrowbe-migrate.requires == [
    "podman-wardrowbe-postgres.service"
    "podman-wardrowbe-redis.service"
    "wardrowbe-secrets.service"
    "wardrowbe-network.service"
  ];
assert lib.hasInfix "pg_isready -h 127.0.0.1" cfg.systemd.services.wardrowbe-migrate.script;
assert lib.hasInfix "redis-cli ping" cfg.systemd.services.wardrowbe-migrate.script;
assert lib.hasInfix "alembic upgrade head" cfg.systemd.services.wardrowbe-migrate.script;
assert all (a: a.assertion) cfg.assertions;
{
  passed = true;
  containerCount = builtins.length names;
  # Force generated OCI units, not just the input attrsets.
  unitLengths = map (n: builtins.stringLength cfg.systemd.units."podman-${n}.service".text) names;
  migrationUnitLength = builtins.stringLength cfg.systemd.units."wardrowbe-migrate.service".text;
}
