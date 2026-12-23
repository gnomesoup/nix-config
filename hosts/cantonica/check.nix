{ pkgs, cantonica }:

let
  keyboardPackage = pkgs.callPackage ./kiosk/keyboard.nix { };
  rotationPackage = pkgs.callPackage ./kiosk/rotation/package.nix { };
in
assert cantonica.networking.hostName == "cantonica";
assert cantonica.system.stateVersion == "26.11";
assert cantonica.nixpkgs.hostPlatform.system == "x86_64-linux";
assert cantonica.boot.loader.systemd-boot.enable;
assert cantonica.boot.loader.systemd-boot.configurationLimit >= 2;
assert cantonica.boot.loader.efi.canTouchEfiVariables;
assert cantonica.services.iptsd.enable;
assert cantonica.hardware.sensor.iio.enable;
assert cantonica.systemd.user.services.cantonica-rotation.unitConfig.ConditionUser == "kiosk";
assert cantonica.systemd.user.services.cantonica-rotation.serviceConfig.Restart == "always";
assert pkgs.lib.hasInfix "input type:touch map_to_output eDP-1" (
  builtins.readFile cantonica.environment.etc."cantonica/sway.conf".source
);
assert pkgs.lib.hasInfix "input type:tablet_tool map_to_output eDP-1" (
  builtins.readFile cantonica.environment.etc."cantonica/sway.conf".source
);
assert builtins.any (patch: patch.name == "ms-surface/0005-ipts") (
  cantonica.boot.kernelPackages.kernel.kernelPatches
);
assert cantonica.fileSystems."/".device == "/dev/disk/by-uuid/721eebf7-1cb3-4e4c-a81b-e8593cddcc69";
assert cantonica.fileSystems."/".fsType == "ext4";
assert cantonica.fileSystems."/boot".device == "/dev/disk/by-uuid/887B-3AD8";
assert builtins.any (
  swap: swap.device == "/dev/disk/by-uuid/fab2330e-61fa-4e55-a583-757d99a14d9d"
) cantonica.swapDevices;
assert cantonica.networking.networkmanager.enable;
assert cantonica.services.tailscale.enable;
assert cantonica.users.users.mpfammatter.isNormalUser;
assert builtins.elem "wheel" cantonica.users.users.mpfammatter.extraGroups;
assert builtins.elem "networkmanager" cantonica.users.users.mpfammatter.extraGroups;
# Adopt the installer-created account without resetting its password.
assert cantonica.users.mutableUsers;
assert cantonica.users.users.mpfammatter.hashedPassword == null;
assert cantonica.users.users.mpfammatter.password == null;
assert cantonica.users.users.mpfammatter.initialPassword == null;
assert cantonica.users.users.mpfammatter.initialHashedPassword == null;
assert cantonica.zramSwap.enable;
assert cantonica.zramSwap.memoryPercent == 50;
assert !cantonica.services.xserver.enable;
assert cantonica.services.greetd.enable;
assert cantonica.services.greetd.settings.initial_session.user == "kiosk";
assert builtins.hasAttr (cantonica.services.greetd.settings.default_session.service
  or "greetd-greeter"
) cantonica.security.pam.services;
assert cantonica.services.greetd.settings.default_session.service == "greetd";
assert cantonica.programs.sway.enable;
assert builtins.elem "graphical-session.target" cantonica.systemd.user.targets.sway-session.bindsTo;
assert cantonica.programs.chromium.enable;
assert cantonica.programs.chromium.extraOpts.PasswordManagerEnabled == false;
assert cantonica.programs.chromium.extraOpts.BrowserSignin == 0;
assert cantonica.programs.chromium.extraOpts.SyncDisabled;
assert cantonica.cantonica.wardrowbe.enable;
assert cantonica.cantonica.wardrowbe.auth.enable;
assert cantonica.services.authelia.instances.wardrowbe.enable;
assert cantonica.services.nginx.virtualHosts."cantonica.tailbb897.ts.net".onlySSL;
assert cantonica.services.nginx.virtualHosts."wardrobe.mmjo.com".onlySSL;
assert
  cantonica.services.nginx.virtualHosts."wardrobe.mmjo.com".locations."/".proxyPass
  == "http://127.0.0.1:18082";
assert
  cantonica.virtualisation.oci-containers.containers.wardrowbe-frontend-public.ports
  == [ "127.0.0.1:18082:3000" ];
assert !(builtins.elem 443 cantonica.networking.firewall.allowedTCPPorts);
assert cantonica.virtualisation.oci-containers.backend == "podman";
assert !cantonica.programs.sway.xwayland.enable;
assert cantonica.users.users.kiosk.isNormalUser;
assert !(builtins.elem "wheel" cantonica.users.users.kiosk.extraGroups);
assert !(builtins.elem "networkmanager" cantonica.users.users.kiosk.extraGroups);
assert cantonica.systemd.user.services.cantonica-browser.unitConfig.ConditionUser == "kiosk";
assert cantonica.systemd.user.services.cantonica-browser.serviceConfig.Restart == "always";
assert pkgs.lib.hasPrefix "${keyboardPackage}/bin/wvkbd-mobintl --hidden --auto "
  cantonica.systemd.user.services.cantonica-keyboard.serviceConfig.ExecStart;
assert cantonica.systemd.user.services.cantonica-wifi.serviceConfig.Restart == "always";
assert cantonica.services.openssh.enable;
assert !cantonica.services.openssh.openFirewall;
assert !cantonica.services.openssh.authorizedKeysInHomedir;
assert cantonica.services.openssh.authorizedKeysFiles == [ "/etc/ssh/authorized_keys.d/%u" ];
assert
  pkgs.lib.sort builtins.lessThan cantonica.services.openssh.settings.AllowUsers == [
    "inigo"
    "mpfammatter"
  ];
assert
  cantonica.users.users.mpfammatter.openssh.authorizedKeys.keys == [
    "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOu2COveGGxh3FJkx2bWG1VCK5kBPxIwOOb7G6xjcIO8 mpfammatter@exegol.local"
  ];
assert cantonica.services.openssh.settings.PermitTTY;
assert cantonica.services.openssh.settings.AuthenticationMethods == "publickey";
assert cantonica.networking.firewall.enable;
assert cantonica.services.openssh.settings.PermitRootLogin == "no";
assert !cantonica.services.openssh.settings.PasswordAuthentication;
assert !cantonica.services.openssh.settings.KbdInteractiveAuthentication;
assert cantonica.services.openssh.settings.DisableForwarding;
assert builtins.elem 22 cantonica.networking.firewall.interfaces.tailscale0.allowedTCPPorts;
assert !(builtins.elem 22 cantonica.networking.firewall.allowedTCPPorts);
assert cantonica.users.users.inigo.extraGroups == [ "systemd-journal" ];
assert !(builtins.elem "wheel" cantonica.users.users.inigo.extraGroups);
assert !(builtins.any (rule: builtins.elem "inigo" rule.users) cantonica.security.sudo.extraRules);
assert pkgs.lib.hasInfix "inigo cantonica=(ALL:ALL) NOTAFTER=20261223045959Z NOPASSWD: ALL"
  cantonica.security.sudo.extraConfig;
assert builtins.length cantonica.users.users.inigo.openssh.authorizedKeys.keys == 1;
assert pkgs.lib.hasPrefix "restrict,from=\"100.69.193.7\",expiry-time=\"20261223050000Z\" " (
  builtins.head cantonica.users.users.inigo.openssh.authorizedKeys.keys
);
assert builtins.elem "flakes" cantonica.nix.settings.experimental-features;
assert builtins.elem "nix-command" cantonica.nix.settings.experimental-features;
assert builtins.elem pkgs.git cantonica.environment.systemPackages;

pkgs.runCommand "cantonica-base-check"
  {
    nativeBuildInputs = [
      pkgs.authelia
      pkgs.nginx
      pkgs.nodejs
      pkgs.openssh
      (pkgs.python3.withPackages (ps: [
        ps.argon2-cffi
        ps.cryptography
      ]))
    ];
    POLKIT_RULES = pkgs.writeText "cantonica-polkit-test-rules.js" cantonica.security.polkit.extraConfig;
    SWAY_CONFIG = cantonica.environment.etc."cantonica/sway.conf".source;
    BROWSER_SCRIPT = cantonica.systemd.user.services.cantonica-browser.serviceConfig.ExecStart;
    WARDROWBE_MIGRATION_SCRIPT = pkgs.writeText "wardrowbe-migration-test-script" cantonica.systemd.services.wardrowbe-migrate.script;
    WARDROWBE_CORE_CHECK = pkgs.writeText "wardrowbe-core-policy.json" (
      builtins.toJSON (import ./wardrowbe/core/check.nix { nixpkgs = pkgs.path; })
    );
    WARDROWBE_AUTH_CHECK = pkgs.writeText "wardrowbe-auth-policy.json" (
      builtins.toJSON (import ./wardrowbe/auth/check.nix { nixpkgs = pkgs.path; })
    );
    WARDROWBE_GATEWAY_FIXTURE = pkgs.writeText "wardrowbe-gateway-fixture.json" (
      let
        policy = import ./wardrowbe/auth/check.nix { nixpkgs = pkgs.path; };
      in
      builtins.toJSON {
        inherit (policy) nginxConfig autheliaSettings;
      }
    );
    GRAPHICAL_SESSION_TARGET = "${cantonica.systemd.package}/example/systemd/user/graphical-session.target";
    KERNEL_CONFIG = cantonica.boot.kernelPackages.kernel.configfile;
    RECOVERY_DIR = ./.;
    inherit keyboardPackage;
    inherit rotationPackage;
    temporarySwitchCheck = import ./temporary-switch-check.nix { inherit pkgs; };
  }
  ''
    test -e "$temporarySwitchCheck"
    test -x "$keyboardPackage/bin/wvkbd-mobintl"
    test -x "$rotationPackage/bin/cantonica-rotation"
    node ${./kiosk/polkit_test.js}
    python ${./kiosk/session_test.py} -v
    python ${./kiosk/browser_target_test.py} -v
    python ${./kiosk/kernel_config_test.py} -v
    python ${./restore_ssh_test.py} -v
    test -s "$WARDROWBE_CORE_CHECK"
    test -s "$WARDROWBE_AUTH_CHECK"
    export PYTHONDONTWRITEBYTECODE=1
    python -m unittest discover -s ${./wardrowbe/core} -p 'test_*.py' -v
    python -m unittest discover -s ${./wardrowbe/auth} -p 'test_*.py' -v
    touch $out
  ''
