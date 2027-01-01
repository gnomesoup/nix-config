{
  description = "One flake to rule them all";

  inputs = {
    # Temporary: avoid the Microsoft GSL build failure on Apple Silicon (see readme.md).
    nixpkgs.url = "github:NixOS/nixpkgs/3bc3e82dc9a58282e18d2d1e24b99bccb66c7289";
    # Temporary: use the last working mcp-nixos dependency set (see readme.md).
    nixpkgs-mcp-nixos.url = "github:NixOS/nixpkgs/2074cc672349f14240fb7ea90d509e0b643e9dd4";
    nix-darwin.url = "github:LnL7/nix-darwin";
    nix-darwin.inputs.nixpkgs.follows = "nixpkgs";

    home-manager = {
      url = "github:nix-community/home-manager";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    freenet-core = {
      url = "github:freenet/freenet-core";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    sops-nix.url = "github:Mic92/sops-nix";
    sops-nix.inputs.nixpkgs.follows = "nixpkgs";

    nixos-hardware = {
      url = "github:NixOS/nixos-hardware";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    nixos-wsl = {
      url = "github:nix-community/NixOS-WSL";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    kickstart-nixvim = {
      url = "github:JMartJonesy/kickstart.nixvim";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    pi-mono = {
      url = "github:badlogic/pi-mono";
      flake = false;
    };

    hermes-agent = {
      # Temporary: keep the revision that builds with the offline pnpm store (see readme.md).
      url = "github:NousResearch/hermes-agent/18ea42187cb1edc6676a11688065743111b26e38";
      inputs.nixpkgs.follows = "nixpkgs";
      inputs.home-manager.follows = "home-manager";
    };

    mcp-nixos = {
      url = "github:utensils/mcp-nixos";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    herdr-src = {
      url = "git+https://github.com/gnomesoup/herdr.git?ref=nav-colemakdh";
      flake = false;
    };

    # kmonad = {
    #   url = "git+https://github.com/kmonad/kmonad?submodules=1&dir=nix";
    #   inputs.nixpkgs.follows = "nixpkgs";
    # };
  };
  outputs =
    inputs@{
      self,
      nix-darwin,
      nixpkgs,
      nixpkgs-mcp-nixos,
      home-manager,
      freenet-core,
      sops-nix,
      kickstart-nixvim,
      nixos-hardware,
      nixos-wsl,
      pi-mono,
      hermes-agent,
      mcp-nixos,
      herdr-src,
      # kmonad,
    }:
    let
      piCodingAgentVersion =
        (builtins.fromJSON (builtins.readFile "${pi-mono}/packages/coding-agent/package.json")).version;

      mkHermesPackage =
        pkgs:
        let
          hermesPackages = hermes-agent.packages.${pkgs.stdenv.hostPlatform.system};
        in
        hermesPackages.default.override (
          {
            pmPackages = pkgs.callPackage ./pkgs/hermes-pm-packages.nix { inherit hermesPackages; };
          }
          # Do not carry this base version over to a different source revision.
          //
            pkgs.lib.optionalAttrs ((hermes-agent.rev or null) == "18ea42187cb1edc6676a11688065743111b26e38")
              {
                version = "0.23.1"; # Last stable ancestor; the stamp retains the exact commit.
              }
          // pkgs.lib.optionalAttrs pkgs.stdenv.hostPlatform.isDarwin {
            callPackage = pkgs.newScope {
              fetchPnpmDeps = pkgs.callPackage ./pkgs/hermes-pnpm-deps.nix { };
            };
          }
        );

      # Keep local package additions in an overlay so every consumer of pkgs
      # (standalone Home Manager, NixOS, and nix-darwin) resolves the same
      # package set. We use this for pi-coding-agent because it is packaged in
      # this repo and needs to be available consistently across hosts without
      # duplicating package wiring in each configuration.
      overlays.default =
        final: prev:
        {
          hermes-desktop = (mkHermesPackage final).hermesDesktop;

          herdr = prev.herdr.overrideAttrs (
            _finalAttrs: previousAttrs: {
              version = "0.9.5";
              src = herdr-src;
              cargoDeps = final.rustPlatform.fetchCargoVendor {
                pname = "herdr";
                version = "0.9.5";
                src = herdr-src;
                hash = "sha256-a6DgQodo+qa5yg/d+yMfsM9EUv2LQRFrqZgmwgVxggE=";
              };
              passthru = (previousAttrs.passthru or { }) // {
                sourceBranch = "nav-colemakdh";
              };
              meta = previousAttrs.meta // {
                changelog = "https://github.com/gnomesoup/herdr/commits/nav-colemakdh";
              };
            }
          );

          herdr-nvim-nav = final.callPackage ./pkgs/herdr-nvim-nav.nix { };

          # Nixpkgs #607352: FastMCP's OAuth storage test blocks the current build.
          mcp-nixos = nixpkgs-mcp-nixos.legacyPackages.${final.stdenv.hostPlatform.system}.mcp-nixos;

          pi-coding-agent = final.callPackage ./pkgs/pi-coding-agent.nix {
            src = pi-mono;
            version = piCodingAgentVersion;
          };
        }
        // nixpkgs.lib.optionalAttrs prev.stdenv.hostPlatform.isDarwin {
          # macOS only: upstream ships no .app bundle, so Launchpad and Spotlight
          # cannot see the raw package.
          hermes-desktop-app = final.callPackage ./pkgs/hermes-desktop-app.nix { };
        };

      supportedSystems = [
        "aarch64-darwin"
        "aarch64-linux"
        "x86_64-darwin"
        "x86_64-linux"
      ];

      forAllSystems = nixpkgs.lib.genAttrs supportedSystems;

      mkPkgs =
        system:
        import nixpkgs {
          inherit system;
          overlays = [ overlays.default ];
        };
    in
    {
      inherit overlays;

      formatter = forAllSystems (system: (mkPkgs system).nixfmt);

      checks.x86_64-linux =
        let
          pkgs = mkPkgs "x86_64-linux";
        in
        {
          zsh-apply =
            let
              linux = self.nixosConfigurations.ferrix.config.home-manager.users.mpfammatter.programs.zsh;
              darwin = self.darwinConfigurations.exegol.config.home-manager.users.mpfammatter.programs.zsh;
              helper = ./users/modules/apply.zsh;
            in
            assert pkgs.lib.hasInfix (builtins.readFile helper) linux.initContent;
            assert pkgs.lib.hasInfix (builtins.readFile helper) darwin.initContent;
            pkgs.runCommand "zsh-apply-check"
              {
                nativeBuildInputs = [
                  pkgs.git
                  pkgs.python3
                  pkgs.zsh
                ];
              }
              ''
                python3 ${./users/modules/apply_test.py} ${helper} \
                  ${pkgs.lib.escapeShellArg linux.shellAliases.apply} \
                  ${pkgs.lib.escapeShellArg darwin.shellAliases.apply} -v
                touch "$out"
              '';

          cantonica-base = import ./hosts/cantonica/check.nix {
            inherit pkgs;
            cantonica = self.nixosConfigurations.cantonica.config;
          };

          cantonica-access =
            let
              withInigoSsh =
                enable:
                (self.nixosConfigurations.cantonica.extendModules {
                  modules = [ { cantonica.inigoSsh.enable = nixpkgs.lib.mkForce enable; } ];
                }).config;
            in
            import ./hosts/cantonica/access-check.nix {
              inherit pkgs;
              cantonica = withInigoSsh true;
              revoked = withInigoSsh false;
            };

          sops-access = import ./hosts/modules/sops-access-check.nix {
            inherit pkgs;
            ferrix = self.nixosConfigurations.ferrix.config;
            hoth = self.nixosConfigurations.hoth.config;
            jedha = self.nixosConfigurations.jedha.config;
          };

          managed-backups = import ./hosts/modules/managed-backup-check.nix {
            inherit pkgs;
            ferrix = self.nixosConfigurations.ferrix.config;
            hoth = self.nixosConfigurations.hoth.config;
          };

          ferrix-backups = import ./hosts/modules/ferrix-backup-check.nix {
            inherit pkgs;
            ferrix = self.nixosConfigurations.ferrix.config;
            hoth = self.nixosConfigurations.hoth.config;
          };

          pi-ask = pkgs.callPackage ./users/modules/pi/pi-ask/package.nix { };
          pi-herdr-orchestration =
            pkgs.callPackage ./users/modules/pi/extensions/herdr-orchestration/package.nix
              { };

          paseo-test = import ./hosts/ferrix/paseo-check.nix {
            inherit pkgs;
            ferrix = self.nixosConfigurations.ferrix.config;
          };

          inigo-silverbullet-plugin = pkgs.callPackage ./hosts/ferrix/inigo-silverbullet/package.nix { };

          inigo-silverbullet-cli = pkgs.callPackage ./hosts/ferrix/silverbullet-cli/package.nix { };

          silverbullet-edge = pkgs.callPackage ./hosts/ferrix/silverbullet-edge/package.nix { };

          silverbullet-search-deployment =
            pkgs.runCommand "silverbullet-search-deployment-check"
              {
                nativeBuildInputs = [ pkgs.python3 ];
                SYNC_PLAN =
                  self.nixosConfigurations.ferrix.config.systemd.services.silverbullet-plug-sync.serviceConfig.ExecStart;
                SERVER_START =
                  self.nixosConfigurations.ferrix.config.systemd.services.silverbullet.serviceConfig.ExecStart;
                EXPECTED_SERVER = pkgs.lib.getExe (
                  pkgs.callPackage ./hosts/ferrix/silverbullet-edge/package.nix { }
                );
              }
              ''
                python3 ${./hosts/ferrix/silverbullet-edge/deployment_test.py}
                touch $out
              '';

          silverbullet-space-move = import ./hosts/ferrix/silverbullet-space-move/package.nix {
            inherit pkgs;
          };

          hermes-node-runtime = pkgs.callPackage ./pkgs/hermes-node-check.nix {
            nodejs = (mkHermesPackage pkgs).hermesNpmLib.nodejs;
          };

          hermes-version =
            let
              hermes = self.nixosConfigurations.ferrix.config.services.hermes-agent;
              inherit (import "${hermes-agent}/nix/moduleCommon.nix" { inherit (pkgs) lib; }) mkDocumentTree;
            in
            pkgs.callPackage ./pkgs/hermes-version-check.nix {
              inherit hermes;
              homeDocuments = mkDocumentTree {
                inherit pkgs;
                documents = hermes.hermesHomeFiles;
              };
              expectedRevision = hermes-agent.rev;
            };

          silverbullet-pi-extension =
            let
              configFile = pkgs.writeText "silverbullet-pi-extension-check.json" (
                builtins.toJSON {
                  allowInsecureHttp = true;
                  baseUrl = "http://127.0.0.1:3000";
                  defaultSpace = "personal";
                  spaces = {
                    personal = {
                      label = "Personal";
                      path = "/";
                    };
                    ksp = {
                      label = "KSP";
                      path = "/ksp";
                    };
                  };
                  tokenFile = "/run/secrets/silverbullet/pi-api-token";
                }
              );
            in
            pkgs.callPackage ./users/modules/pi/extensions/silverbullet/package.nix {
              inherit configFile;
            };

          silverbullet-plug-sync =
            let
              plug = import ./hosts/ferrix/silverbullet-vim-layout/package.nix { inherit pkgs; };
              syncScript = pkgs.replaceVars ./hosts/ferrix/silverbullet-plug-sync.py {
                baseUrl = "http://127.0.0.1:3000";
                contentType = "application/javascript";
                filePathOnDisk = "${plug}/silverbullet-vim-layout.plug.js";
                filePathInSpace = "_plug/silverbullet-vim-layout.plug.js";
                spacePrefixes = builtins.toJSON [
                  [
                    "Personal"
                    ""
                  ]
                  [
                    "KSP"
                    "/ksp"
                  ]
                ];
                tokenFile = "/run/secrets/silverbullet/pi-api-token";
              };
            in
            pkgs.runCommand "silverbullet-plug-sync-check" { nativeBuildInputs = [ pkgs.python3 ]; } ''
              cp ${syncScript} silverbullet-plug-sync.py
              cp ${./hosts/ferrix/silverbullet-plug-sync_test.py} silverbullet-plug-sync_test.py
              python3 -m unittest -v silverbullet-plug-sync_test.py
              touch $out
            '';

          silverbullet-theme-sync =
            pkgs.runCommand "silverbullet-theme-sync-check"
              {
                nativeBuildInputs = [ pkgs.python3 ];
                THEME_SYNC_PLAN =
                  self.nixosConfigurations.ferrix.config.systemd.services.silverbullet-plug-sync.serviceConfig.ExecStart;
                THEME_SOURCE = ./hosts/ferrix/silverbullet-spacemacs-notebook.md;
              }
              ''
                python3 ${./hosts/ferrix/silverbullet-theme-sync_test.py} -v
                touch $out
              '';

          silverbullet-calendar-proxy =
            pkgs.runCommand "silverbullet-calendar-proxy-check" { nativeBuildInputs = [ pkgs.python3 ]; }
              ''
                cp ${./hosts/ferrix/silverbullet-calendar-proxy.py} silverbullet-calendar-proxy.py
                cp ${./hosts/ferrix/silverbullet-calendar-proxy_test.py} silverbullet-calendar-proxy_test.py
                python3 -m unittest -v silverbullet-calendar-proxy_test.py
                touch $out
              '';

          silverbullet-git-setup =
            pkgs.runCommand "silverbullet-git-setup-check"
              {
                nativeBuildInputs = [
                  pkgs.git
                  pkgs.python3
                ];
              }
              ''
                cp ${./hosts/ferrix/silverbullet-git-setup.py} silverbullet-git-setup.py
                cp ${./hosts/ferrix/silverbullet-git-setup_test.py} silverbullet-git-setup_test.py
                python3 -m unittest -v silverbullet-git-setup_test.py
                touch $out
              '';

          silverbullet-icalendar = import ./hosts/ferrix/silverbullet-icalendar/package.nix { inherit pkgs; };

          silverbullet-journal-navigation =
            import ./hosts/ferrix/silverbullet-journal-navigation/package.nix
              { inherit pkgs; };

          silverbullet-vim-layout =
            let
              plug = import ./hosts/ferrix/silverbullet-vim-layout/package.nix { inherit pkgs; };
            in
            assert builtins.length plug.activeEntries == 16;
            assert plug.langmap == "mh,nj,ek,il,kn,KN,li,LI,fe,FE,hm,tf,TF,jt,JT,NJ";
            plug;
        };

      apps = forAllSystems (
        system:
        let
          pkgsFor = mkPkgs system;
          package = pkgsFor.pi-coding-agent;

          # hermes-agent publishes no `desktop` package for x86_64-darwin, so
          # the app is exposed only where the upstream flake actually builds.
          hermesDesktopSystems = [
            "x86_64-linux"
            "aarch64-linux"
            "aarch64-darwin"
          ];
        in
        {
          update-pi-coding-agent = {
            type = "app";
            program = package.passthru.updateScript;
          };
        }
        // nixpkgs.lib.optionalAttrs (builtins.elem system hermesDesktopSystems) {
          hermes-desktop = {
            type = "app";
            program = nixpkgs.lib.getExe pkgsFor.hermes-desktop;
          };
        }
      );

      packages.x86_64-linux.pi-coding-agent = (mkPkgs "x86_64-linux").pi-coding-agent;

      homeConfigurations = {
        "mpfammatter-linux" = home-manager.lib.homeManagerConfiguration {
          pkgs = mkPkgs "x86_64-linux";
          modules = [
            sops-nix.homeManagerModules.sops
            kickstart-nixvim.homeManagerModules.default
            ./users/mpfammatter.nix
          ];
        };
      };

      # Build nixos flake using:
      # $ nixos-rebuild build --flake .#<ComputerName>
      nixosConfigurations = {
        "cantonica" = nixpkgs.lib.nixosSystem {
          system = "x86_64-linux";
          modules = [
            ./hosts/cantonica
            nixos-hardware.nixosModules.microsoft-surface-pro-intel
            sops-nix.nixosModules.sops
            home-manager.nixosModules.home-manager
            {
              home-manager.useGlobalPkgs = true;
              home-manager.useUserPackages = true;
              home-manager.backupFileExtension = "backup";
              home-manager.users.mpfammatter =
                { pkgs, ... }:
                {
                  imports = [
                    ./users/modules/mpfammatter-base.nix
                    ./users/modules/vimBindingKeyboardLayout.nix
                    ./users/modules/zsh.nix
                  ];
                  home.packages = [ pkgs.neovim ];
                };
            }
          ];
        };

        "hoth" = nixpkgs.lib.nixosSystem {
          system = "x86_64-linux";
          modules = [
            ./hosts/hoth
            sops-nix.nixosModules.sops
            home-manager.nixosModules.home-manager
            {
              nixpkgs.overlays = [ overlays.default ];
              home-manager.useGlobalPkgs = true;
              home-manager.useUserPackages = true;
              home-manager.sharedModules = [
                sops-nix.homeManagerModules.sops
                kickstart-nixvim.homeManagerModules.default
              ];
              home-manager.users.mpfammatter = import ./users/mpfammatter.nix;
              home-manager.backupFileExtension = "backup";
            }
          ];
        };
        "ferrix" = nixpkgs.lib.nixosSystem {
          system = "x86_64-linux";
          specialArgs = {
            inherit mkHermesPackage;
            mcpNixos = mcp-nixos;
          };
          modules = [
            ./hosts/ferrix
            hermes-agent.nixosModules.default
            sops-nix.nixosModules.sops
            home-manager.nixosModules.home-manager
            {
              nixpkgs.overlays = [ overlays.default ];
              home-manager.useGlobalPkgs = true;
              home-manager.useUserPackages = true;
              home-manager.sharedModules = [
                sops-nix.homeManagerModules.sops
                kickstart-nixvim.homeManagerModules.default
              ];
              home-manager.users.mpfammatter = import ./users/mpfammatter-ui.nix;
              home-manager.backupFileExtension = "backup";
            }
          ];
        };
        "nixvm" = nixpkgs.lib.nixosSystem {
          system = "x86_64-linux";
          modules = [
            ./hosts/nixvm
            sops-nix.nixosModules.sops
            home-manager.nixosModules.home-manager
            {
              nixpkgs.overlays = [ overlays.default ];
              home-manager.useGlobalPkgs = true;
              home-manager.useUserPackages = true;
              home-manager.sharedModules = [
                sops-nix.homeManagerModules.sops
                kickstart-nixvim.homeManagerModules.default
              ];
              home-manager.users.mpfammatter = import ./users/mpfammatter.nix;
              home-manager.backupFileExtension = "backup";
            }
          ];
        };
      };

      nixosConfigurations = {
        "jedha" = nixpkgs.lib.nixosSystem {
          specialArgs = { inherit nixos-wsl; };
          system = "x86_64-linux";
          modules = [
            ./hosts/jedha
            sops-nix.nixosModules.sops
            home-manager.nixosModules.home-manager
            {
              nixpkgs.overlays = [ overlays.default ];
              home-manager.useGlobalPkgs = true;
              home-manager.useUserPackages = true;
              home-manager.sharedModules = [
                kickstart-nixvim.homeManagerModules.default
              ];
              home-manager.users.mpfammatter = import ./users/jedha.nix;
              home-manager.backupFileExtension = "backup";
            }
          ];
        };
      };

      # Build darwin flake using:
      # $ darwin-rebuild build --flake .#Tests-Virtual-Machine
      darwinConfigurations = {
        "Tests-Virtual-Machine" = nix-darwin.lib.darwinSystem {
          specialArgs = {
            inherit self;
          };
          modules = [
            ./hosts/Tests-Virtual-Machine
            home-manager.darwinModules.home-manager
            {
              nixpkgs.overlays = [ overlays.default ];
              home-manager.useGlobalPkgs = true;
              home-manager.useUserPackages = true;
              home-manager.sharedModules = [
                sops-nix.homeManagerModules.sops
                kickstart-nixvim.homeManagerModules.default
              ];
              home-manager.users.test = import ./users/test.nix;
              home-manager.backupFileExtension = "backup";
            }
          ];
        };

        "Coruscant" = nix-darwin.lib.darwinSystem {
          specialArgs = {
            inherit self;
          };
          modules = [
            ./hosts/Coruscant
            home-manager.darwinModules.home-manager
            {
              nixpkgs.overlays = [ overlays.default ];
              home-manager.useGlobalPkgs = true;
              home-manager.useUserPackages = true;
              home-manager.sharedModules = [
                sops-nix.homeManagerModules.sops
                kickstart-nixvim.homeManagerModules.default
              ];
              home-manager.users.mpfammatter = import ./users/mpfammatter-ui.nix;
              home-manager.backupFileExtension = "backup";
            }
          ];
        };

        "exegol" = nix-darwin.lib.darwinSystem {
          specialArgs = {
            inherit self freenet-core;
          };
          modules = [
            ./hosts/exegol
            home-manager.darwinModules.home-manager
            {
              nixpkgs.overlays = [ overlays.default ];
              home-manager.useGlobalPkgs = true;
              home-manager.useUserPackages = true;
              home-manager.sharedModules = [
                sops-nix.homeManagerModules.sops
                kickstart-nixvim.homeManagerModules.default
              ];
              home-manager.users.mpfammatter = import ./users/mpfammatter-ui.nix;
              home-manager.backupFileExtension = "backup";
            }
          ];
        };
      };

      # Expose the package set, including overlays, for convenience.
      darwinPackages = self.darwinConfigurations."Tests-Virtual-Machine".pkgs;
    };
}
