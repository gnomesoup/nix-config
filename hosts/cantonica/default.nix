{ config, pkgs, ... }:

{
  imports = [
    ./backups.nix
    ./hardware-configuration.nix
    ./kiosk.nix
    ./ssh.nix
    ./wardrowbe-auth.nix
    ./wardrowbe-core.nix
  ];

  boot.loader.systemd-boot = {
    enable = true;
    configurationLimit = 5;
  };
  boot.loader.efi.canTouchEfiVariables = true;

  # Touch requires both the Surface-patched kernel and its userspace daemon.
  hardware.microsoft-surface.kernelVersion = "longterm";
  services.iptsd.enable = true;
  cantonica.wardrowbe.enable = true;
  cantonica.wardrowbe.auth.enable = true;

  nix.settings = {
    experimental-features = [
      "nix-command"
      "flakes"
    ];
    # Leave headroom for interactive use on the 4 GB Surface.
    max-jobs = 1;
    cores = 2;
  };
  nix.gc = {
    automatic = true;
    dates = "weekly";
    options = "--delete-older-than 14d";
  };
  nixpkgs.config.allowUnfree = true;

  networking.hostName = "cantonica";
  networking.networkmanager.enable = true;

  time.timeZone = "America/New_York";
  i18n.defaultLocale = "en_US.UTF-8";

  # Retain the installer-created password and existing NetworkManager profiles.
  users.mutableUsers = true;
  users.users.mpfammatter = {
    isNormalUser = true;
    shell = pkgs.zsh;
    extraGroups = [
      "wheel"
      "networkmanager"
    ];
  };

  environment.systemPackages = with pkgs; [
    curl
    git
    htop
    vim
  ];

  programs.direnv.enable = true;
  programs.zsh.enable = true;

  # Enroll interactively with `sudo tailscale up`; keep auth keys out of Git.
  services.tailscale.enable = true;
  # Sway handles short presses without interrupting the Wardrowbe server.
  services.logind.settings.Login.HandlePowerKey = "ignore";
  # NixOS already sets reloadIfChanged for logind, so this reloads the unit.
  systemd.services.systemd-logind.restartTriggers = [
    config.environment.etc."systemd/logind.conf".source
  ];
  cantonica.inigoSsh.enable = true;

  zramSwap = {
    enable = true;
    memoryPercent = 50;
  };

  # Preserve the installer version when evolving the kiosk configuration.
  system.stateVersion = "26.11";
}
