{
  config,
  lib,
  pkgs,
  ...
}:
let
  cfg = config.cantonica.wardrowbe;
  state = "/var/lib/wardrowbe";
  backendImage = "ghcr.io/anyesh/wardrowbe@sha256:8874d61182344f5e9cf354d49059d67e5389fabdc5d7a2bf3944151f55fb1a14";
  frontendImage = "ghcr.io/anyesh/wardrowbe@sha256:3d90492983bfc039f3c030d9ba3dfb441f006c2f93940627565fae7e115e4d64";
  origin = "https://wardrobe.mmjo.com";
  localOrigin = "https://cantonica.tailbb897.ts.net";
  rembgModel = pkgs.fetchurl {
    url = "https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2netp.onnx";
    hash = "sha256-MJyEaSWN2nQnk9zg6+qObdOTF0+Jk0cz7MixTHb03dg=";
  };
  appEnvironment = {
    PUID = "984";
    PGID = "984";
    DEBUG = "false";
    APP_URL = origin;
    CORS_ORIGINS = builtins.toJSON [
      origin
      localOrigin
    ];
    REDIS_URL = "redis://wardrowbe-redis:6379/0";
    STORAGE_PATH = "/data/uploads";
    # Ollama accepts the short MagicDNS Host, not the Serve FQDN.
    AI_BASE_URL = "http://ksp-d050:8444/v1";
    AI_VISION_MODEL = "qwen3.5:9b";
    AI_TEXT_MODEL = "qwen3.5:9b";
    AI_REASONING_EFFORT = "none";
    AI_TAGGING_CONCURRENCY = "1";
    IMAGE_WORKER_CONCURRENCY = "1";
    # Host Nginx replaces X-Forwarded-For with the validated client address.
    # Next's API route relays that single normalized proxy hop.
    TRUSTED_PROXY_COUNT = "1";
    MAX_IMAGE_MEGAPIXELS = "12";
    MAX_UPLOAD_SIZE_MB = "20";
    OMP_NUM_THREADS = "1";
    OPENBLAS_NUM_THREADS = "1";
  };
  base = memory: cpus: {
    pull = "missing";
    # Dedicated bridge, not --internal: off-host AI requires egress.
    extraOptions = [
      "--network=wardrowbe"
      "--memory=${memory}"
      "--memory-swap=${memory}"
      "--cpus=${cpus}"
      "--pids-limit=256"
    ];
  };
  app =
    memory: cpus:
    (base memory cpus)
    // {
      image = backendImage;
      environment = appEnvironment;
      environmentFiles = [ "${state}/secrets/backend.env" ];
      volumes = [ "${state}/uploads:/data/uploads" ];
      # Keep the upstream root entrypoint: it remaps appuser, fixes volume ownership,
      # then gosu drops privileges. Do not force user/cap-drop ALL here.
    };
  names = [
    "postgres"
    "redis"
    "backend"
    "frontend"
    "worker"
    "image-worker"
  ];
  prerequisites = [
    "wardrowbe-secrets.service"
    "wardrowbe-network.service"
  ];
  envArguments = lib.concatStringsSep " " (
    lib.mapAttrsToList (key: value: "--env ${lib.escapeShellArg "${key}=${value}"}") appEnvironment
  );
in
{
  options.cantonica.wardrowbe.enable = lib.mkEnableOption "local Wardrowbe core (requires an authenticating host proxy)";

  config = lib.mkIf cfg.enable {
    users.groups.wardrowbe.gid = 984;
    users.users.wardrowbe = {
      uid = 984;
      group = "wardrowbe";
      isSystemUser = true;
    };
    systemd.tmpfiles.rules = [
      "d ${state} 0700 root root -"
      "d ${state}/secrets 0700 root root -"
      # The image entrypoints take ownership of these bind mounts. Subsequent
      # tmpfiles runs must not take ownership back from the running containers.
      "d ${state}/postgres 0700 :root :root -"
      "d ${state}/redis 0700 :root :root -"
      "d ${state}/uploads 0700 wardrowbe wardrowbe -"
      "d ${state}/rembg-models 0700 wardrowbe wardrowbe -"
    ];

    virtualisation.oci-containers = {
      backend = "podman";
      containers = {
        wardrowbe-postgres = (base "256m" "0.5") // {
          image = "docker.io/library/postgres@sha256:9b8a3e9df409af98166c2faa940273f65a7a09fe4d5639c12027106aaaf3f8c1";
          environment = {
            POSTGRES_USER = "wardrobe";
            POSTGRES_DB = "wardrobe";
          };
          environmentFiles = [ "${state}/secrets/postgres.env" ];
          volumes = [ "${state}/postgres:/var/lib/postgresql/data" ];
          cmd = [
            "postgres"
            "-c"
            "shared_buffers=64MB"
            "-c"
            "max_connections=30"
          ];
        };
        wardrowbe-redis = (base "128m" "0.25") // {
          image = "docker.io/library/redis@sha256:7f7d30b7fdd09467bac58198a1f166dd69789d348d4fe859cccb20e0cf287fbe";
          volumes = [ "${state}/redis:/data" ];
          cmd = [
            "redis-server"
            "--appendonly"
            "yes"
            "--appendfsync"
            "everysec"
            "--maxmemory"
            "80mb"
            "--maxmemory-policy"
            "noeviction"
          ];
        };
        wardrowbe-backend = (app "384m" "1") // {
          ports = [ "127.0.0.1:18081:8000" ];
          cmd = [
            "uvicorn"
            "app.main:app"
            # Mobile OIDC callback query strings carry authorization codes.
            "--no-access-log"
            "--host"
            "0.0.0.0"
            "--port"
            "8000"
            "--workers"
            "1"
          ];
        };
        wardrowbe-frontend = (base "256m" "0.5") // {
          image = frontendImage;
          ports = [ "127.0.0.1:18080:3000" ];
          environment = {
            NEXTAUTH_URL = localOrigin;
            BACKEND_URL = "http://wardrowbe-backend:8000";
            DEV_MODE = "false";
            NODE_ENV = "production";
            NEXT_TELEMETRY_DISABLED = "1";
          };
          environmentFiles = [ "${state}/secrets/frontend.env" ];
          dependsOn = [ "wardrowbe-backend" ];
        };
        wardrowbe-worker = (app "384m" "0.75") // {
          cmd = [
            "arq"
            "app.workers.worker.WorkerSettings"
          ];
        };
        # Full-size images can exceed 768 MiB even with the smaller model.
        wardrowbe-image-worker = (app "1280m" "0.75") // {
          environment = appEnvironment // {
            BG_REMOVAL_MODEL = "u2netp";
            REMBG_HOME = "/opt/wardrowbe-rembg";
          };
          cmd = [
            "arq"
            "app.workers.image_worker.ImageWorkerSettings"
          ];
          volumes = [
            "${state}/uploads:/data/uploads"
            "${rembgModel}:/opt/wardrowbe-rembg/models/u2netp/u2netp.onnx:ro"
          ];
        };
      };
    };

    systemd.services = {
      wardrowbe-secrets = {
        description = "Initialize persistent Wardrowbe credentials without rotation";
        requires = [ "systemd-tmpfiles-setup.service" ];
        after = [ "systemd-tmpfiles-setup.service" ];
        serviceConfig = {
          Type = "oneshot";
          RemainAfterExit = true;
          UMask = "0077";
          User = "root";
          ExecStart = "${pkgs.python3}/bin/python3 ${./wardrowbe/core/bootstrap.py} ${state}/secrets";
          NoNewPrivileges = true;
          ProtectSystem = "strict";
          ProtectHome = true;
          ReadWritePaths = [ "${state}/secrets" ];
          PrivateTmp = true;
        };
      };
      wardrowbe-network = {
        description = "Dedicated Wardrowbe Podman bridge";
        after = [ "systemd-tmpfiles-setup.service" ];
        path = [ pkgs.podman ];
        script = ''
          podman network exists wardrowbe || podman network create --driver bridge wardrowbe
        '';
        serviceConfig = {
          Type = "oneshot";
          RemainAfterExit = true;
        };
      };
      wardrowbe-migrate = {
        description = "Wait for local Wardrowbe DB/Redis, then migrate the pinned schema";
        requires = [
          "podman-wardrowbe-postgres.service"
          "podman-wardrowbe-redis.service"
        ]
        ++ prerequisites;
        after = [
          "podman-wardrowbe-postgres.service"
          "podman-wardrowbe-redis.service"
        ]
        ++ prerequisites;
        restartTriggers = [
          backendImage
          (builtins.toJSON appEnvironment)
        ];
        path = [
          pkgs.podman
          pkgs.coreutils
        ];
        script = ''
          ready=0
          for attempt in $(seq 1 90); do
            # TCP excludes PostgreSQL's temporary unix-only initialization server.
            if podman exec wardrowbe-postgres pg_isready -h 127.0.0.1 -U wardrobe -d wardrobe >/dev/null 2>&1 \
              && [ "$(podman exec wardrowbe-redis redis-cli ping 2>/dev/null)" = PONG ]; then
              ready=1
              break
            fi
            sleep 2
          done
          if [ "$ready" != 1 ]; then
            echo "Wardrowbe database/queue readiness timed out" >&2
            exit 1
          fi
          exec podman run --rm --replace --name wardrowbe-migration \
            --pull=missing --network=wardrowbe --memory=512m --memory-swap=512m \
            --cpus=0.75 --pids-limit=256 \
            --env-file=${state}/secrets/backend.env ${envArguments} \
            --volume=${state}/uploads:/data/uploads \
            ${backendImage} alembic upgrade head
        '';
        preStop = "${pkgs.podman}/bin/podman stop --ignore wardrowbe-migration";
        postStop = "${pkgs.podman}/bin/podman rm --force --ignore wardrowbe-migration";
        serviceConfig = {
          Type = "oneshot";
          RemainAfterExit = true;
          TimeoutStartSec = 600;
          UMask = "0077";
        };
      };
    }
    // lib.listToAttrs (
      map (
        name:
        lib.nameValuePair "podman-wardrowbe-${name}" {
          requires =
            prerequisites
            ++ lib.optional (builtins.elem name [
              "backend"
              "worker"
              "image-worker"
            ]) "wardrowbe-migrate.service";
          # OCI's default network-online dependency is unnecessary with cached images
          # and can stall offline boots. This stack needs only its local bridge/DB.
          wants = lib.mkForce [ ];
          after = lib.mkForce (
            prerequisites
            ++ lib.optional (builtins.elem name [
              "backend"
              "worker"
              "image-worker"
            ]) "wardrowbe-migrate.service"
            ++ lib.optional (name == "frontend") "podman-wardrowbe-backend.service"
          );
          serviceConfig.RestartSec = "5s";
        }
      ) names
    );
  };
}
