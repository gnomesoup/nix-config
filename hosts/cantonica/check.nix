{ pkgs, cantonica }:

assert cantonica.networking.hostName == "cantonica";
assert cantonica.system.stateVersion == "26.11";
assert cantonica.nixpkgs.hostPlatform.system == "x86_64-linux";
assert cantonica.boot.loader.systemd-boot.enable;
assert cantonica.boot.loader.efi.canTouchEfiVariables;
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
assert !cantonica.services.openssh.enable;
assert builtins.elem "flakes" cantonica.nix.settings.experimental-features;
assert builtins.elem "nix-command" cantonica.nix.settings.experimental-features;
assert builtins.elem pkgs.git cantonica.environment.systemPackages;

pkgs.runCommand "cantonica-base-check" { } ''
  touch $out
''
