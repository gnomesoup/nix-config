{
  pkgs,
  vars,
  self,
  freenet-core,
  ...
}:

let
  freenet = freenet-core.packages.${pkgs.stdenv.hostPlatform.system}.freenet.overrideAttrs (old: {
    # zstd-sys probes libzstd with pkg-config and requests static linkage.
    nativeBuildInputs = (old.nativeBuildInputs or [ ]) ++ [ pkgs.pkg-config ];
    buildInputs = (old.buildInputs or [ ]) ++ [ (pkgs.zstd.override { enableStatic = true; }) ];
  });
in
{
  imports = [
    ../modules/appleDefaults.nix
    ../modules/default-zsh.nix
    ../modules/fonts.nix
    ../modules/homebrew.nix
  ];

  environment.systemPackages = with pkgs; [
    htop
    vim
    git
    python3
    nixpkgs-fmt
    raycast
    utm
    borgbackup
    sops
    age
    freenet
  ];

  environment.variables.HOMEBREW_UPGRADE_GREEDY_CASKS = "microsoft-outlook microsoft-teams";

  # Remove Determinate before activation; nix-darwin then manages upstream Nix.
  nix.enable = true;
  nix.settings.experimental-features = "nix-command flakes";
  nix.settings.download-buffer-size = 524288000;

  # nix.settings.extra-nix-path = "nixpkgs=flake:nixpkgs";

  system.configurationRevision = self.rev or self.dirtyRev or null;

  # Used for backwards compatibility, please read the changelog before changing.
  # $ darwin-rebuild changelog
  system.stateVersion = 5;

  system.primaryUser = "mpfammatter";

  system.defaults.CustomUserPreferences."com.github.InputLeap" = {
    autoHide = true;
    autoStart = true;
    groupClientChecked = true;
    groupServerChecked = false;
    "internalConfig.screenSaverSync" = false;
    minimizeToTray = true;
    screenName = "exegol.local";
    serverHostname = "rnieukirk5540";
    startedBefore = true;
    useExternalConfig = false;
    useInternalConfig = false;
    wizardLastRun = 9;
  };

  # The platform the configuration will be used on.
  nixpkgs = {
    hostPlatform = "aarch64-darwin";
    config.allowUnfree = true;
    config.allowBroken = true;
    # direnv's Darwin test suite currently hangs in zsh on this host, which
    # blocks darwin-rebuild while the package is built locally.
    overlays = [
      (final: prev: {
        direnv = prev.direnv.overrideAttrs (_: {
          doCheck = false;
        });

        # Use the pinned upstream app instead of compiling Logseq locally.
        logseq = final.callPackage ./logseq-bin.nix { };
      })
    ];
  };

  services = {
    tailscale.enable = true;
  };

  launchd.user.agents = {
    freenet = {
      serviceConfig = {
        ProgramArguments = [
          "${freenet}/bin/freenet"
          "network"
          "--disable-auto-update"
        ];
        RunAtLoad = true;
        KeepAlive.SuccessfulExit = false;
        ThrottleInterval = 10;
        StandardOutPath = "/Users/mpfammatter/Library/Logs/freenet.out.log";
        StandardErrorPath = "/Users/mpfammatter/Library/Logs/freenet.err.log";
      };
    };

    input-leap-client = {
      serviceConfig = {
        ProgramArguments = [
          "${pkgs.input-leap}/bin/input-leapc"
          "--no-daemon"
          "--name"
          "exegol.local"
          "rnieukirk5540"
        ];
        RunAtLoad = true;
        KeepAlive = {
          Crashed = true;
          SuccessfulExit = false;
        };
        StandardOutPath = "/Users/mpfammatter/Library/Logs/input-leap.out.log";
        StandardErrorPath = "/Users/mpfammatter/Library/Logs/input-leap.err.log";
      };
    };
  };

  users.users.mpfammatter = {
    name = "mpfammatter";
    home = "/Users/mpfammatter";
  };
}
