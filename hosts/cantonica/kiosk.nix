{
  config,
  lib,
  pkgs,
  ...
}:

let
  keyboard = pkgs.callPackage ./kiosk/keyboard.nix { };
  rotation = pkgs.callPackage ./kiosk/rotation/package.nix { };
  wifi = pkgs.callPackage ./wifi/package.nix { };
  startPage = ./kiosk/start.html;
  wardrowbeEnabled = config.cantonica.wardrowbe.enable or false;
  browserUrl =
    if wardrowbeEnabled then "https://cantonica.tailbb897.ts.net" else "file://${startPage}";
  browserMatch =
    if wardrowbeEnabled then
      ''app_id="^chrome-cantonica[.]tailbb897[.]ts[.]net__-Default$"''
    else
      ''app_id="^chrome-" title="^Cantonica · Wardrobe$"'';
  browser = pkgs.writeShellScript "cantonica-browser" ''
    set -euo pipefail
    ${lib.optionalString wardrowbeEnabled ''
      # Wait for the local password gateway, never for off-host AI or internet.
      while ! ${pkgs.curl}/bin/curl --silent --fail --connect-timeout 2 --max-time 3 \
        https://cantonica.tailbb897.ts.net/authelia/api/health >/dev/null; do
        ${pkgs.coreutils}/bin/sleep 2
      done
    ''}
    exec ${pkgs.chromium}/bin/chromium \
      --ozone-platform=wayland --enable-wayland-ime \
      --no-first-run --no-default-browser-check \
      --disable-session-crashed-bubble --password-store=basic \
      --class=cantonica-browser \
      --user-data-dir="$HOME/.local/share/cantonica/chromium" \
      --app=${browserUrl}
  '';
  keyboardControl = pkgs.writeShellScriptBin "cantonica-keyboard" ''
    set -euo pipefail
    case "''${1:-toggle}" in
      toggle) signal=RTMIN ;;
      show) signal=USR2 ;;
      hide) signal=USR1 ;;
      *) exit 64 ;;
    esac
    ${pkgs.procps}/bin/pkill -"$signal" -x wvkbd-mobintl || true
  '';
  homeControl = pkgs.writeShellScript "cantonica-home" ''
    exec ${config.programs.sway.package}/bin/swaymsg '[con_mark="wardrobe"] focus'
  '';
  rotationControl = pkgs.writeShellScript "cantonica-rotation-toggle" ''
    exec ${pkgs.systemd}/bin/systemctl --user kill --kill-whom=main --signal=SIGUSR1 cantonica-rotation.service
  '';
  barConfig = pkgs.writeText "cantonica-waybar.json" (
    builtins.toJSON {
      layer = "top";
      position = "top";
      height = 44;
      exclusive = true;
      "fixed-center" = true;
      "modules-left" = [
        "custom/power"
        "custom/home"
      ];
      "modules-center" = [ "clock" ];
      "modules-right" = [
        "custom/wifi"
        "custom/keyboard"
        "custom/rotation"
        "battery"
      ];
      "custom/power" = {
        format = "";
        "tooltip-format" = "Power · Restart only";
        menu = "on-click";
        "menu-file" = "${./kiosk/power-menu.xml}";
        "menu-actions".reboot = "${pkgs.systemd}/bin/systemctl --no-ask-password reboot";
      };
      "custom/home" = {
        format = "";
        "tooltip-format" = "Return to Wardrowbe";
        "on-click" = "${homeControl}";
      };
      clock = {
        format = "{:%A, %B %d, %Y · %H:%M}";
        tooltip = false;
      };
      "custom/wifi" = {
        format = "";
        "tooltip-format" = "Wi-Fi settings";
        "on-click" = "${wifi}/bin/cantonica-wifi";
      };
      "custom/keyboard" = {
        format = "";
        "tooltip-format" = "Toggle on-screen keyboard";
        "on-click" = "${keyboardControl}/bin/cantonica-keyboard";
      };
      "custom/rotation" = {
        exec = "${rotation}/bin/cantonica-rotation status";
        "return-type" = "json";
        format = "{icon}";
        "format-icons" = {
          auto = "";
          locked = "";
          offline = "";
        };
        interval = 1;
        "on-click" = "${rotationControl}";
        tooltip = true;
      };
      battery = {
        format = "{icon}";
        "format-charging" = "{icon} ";
        "format-plugged" = "{icon} ";
        "format-icons" = [
          ""
          ""
          ""
          ""
          ""
        ];
        "tooltip-format" = "Battery · {capacity}%";
        states = {
          critical = 15;
        };
      };
    }
  );
  startServices = pkgs.writeShellScript "cantonica-start-session-services" ''
    set -euo pipefail
    while ${config.programs.sway.package}/bin/swaymsg -t get_version >/dev/null; do
      if ${pkgs.dbus}/bin/dbus-update-activation-environment --systemd \
          WAYLAND_DISPLAY SWAYSOCK XDG_CURRENT_DESKTOP DBUS_SESSION_BUS_ADDRESS &&
        ${pkgs.systemd}/bin/systemctl --user import-environment \
          WAYLAND_DISPLAY SWAYSOCK XDG_CURRENT_DESKTOP DBUS_SESSION_BUS_ADDRESS &&
        ${pkgs.systemd}/bin/systemctl --user start \
          sway-session.target cantonica-kiosk.target; then
        exit 0
      fi
      ${pkgs.coreutils}/bin/sleep 3
    done
    exit 1
  '';
  swayConfig = pkgs.writeText "cantonica-sway.conf" ''
    output * bg #f5f1e9 solid_color
    output eDP-1 scale 2
    default_border none
    default_floating_border none
    # Fit both orientations of the built-in panel, leaving room for the bar.
    floating_maximum_size 872 x 824
    focus_follows_mouse no
    mouse_warping none
    workspace_auto_back_and_forth no
    seat * hide_cursor 4000
    input type:keyboard xkb_layout us
    input type:touchpad tap enabled
    input type:touchpad natural_scroll enabled
    input type:touch map_to_output eDP-1
    input type:tablet_tool map_to_output eDP-1
    for_window [${browserMatch}] mark --add wardrobe, border none
    for_window [floating] move position center
    for_window [app_id="^xdg-desktop-portal-gtk$"] floating enable, resize set width 94 ppt height 88 ppt, move position center, focus
    # Keep the complete chooser above the 300px keyboard at the Surface's
    # 1368x912 logical resolution. Floating windows do not reflow automatically.
    for_window [app_id="com.mmjo.cantonica.wifi"] floating enable, resize set width 86 ppt height 500 px, move position 7 ppt 12 px
    bindsym --locked --inhibited --no-repeat XF86PowerOff output eDP-1 power toggle
    bindsym Ctrl+Mod1+w exec ${wifi}/bin/cantonica-wifi
    bindsym Ctrl+Mod1+k exec ${keyboardControl}/bin/cantonica-keyboard
    bindsym Ctrl+Mod1+r exec ${pkgs.systemd}/bin/systemctl --user restart cantonica-browser.service
    exec ${startServices}
  '';
  session = pkgs.writeShellScript "cantonica-kiosk-session" ''
    set -uo pipefail
    export XDG_CURRENT_DESKTOP=sway
    export XDG_SESSION_TYPE=wayland
    export GTK_THEME=Adwaita
    while true; do
      ${config.programs.sway.package}/bin/sway --config /etc/cantonica/sway.conf
      ${pkgs.systemd}/bin/systemctl --user stop \
        cantonica-kiosk.target sway-session.target graphical-session.target || true
      ${pkgs.coreutils}/bin/sleep 3
    done
  '';
  mkService = description: command: {
    inherit description;
    wantedBy = [ "cantonica-kiosk.target" ];
    partOf = [ "cantonica-kiosk.target" ];
    unitConfig.ConditionUser = "kiosk";
    serviceConfig = {
      ExecStart = command;
      Restart = "always";
      RestartSec = 3;
      UMask = "0077";
    };
    environment = {
      GDK_BACKEND = "wayland";
      GTK_THEME = "Adwaita";
    };
  };
in
{
  programs.chromium = {
    enable = true;
    extraOpts = {
      PasswordManagerEnabled = false;
      BrowserSignin = 0;
      SyncDisabled = true;
    };
  };
  programs.sway = {
    enable = true;
    wrapperFeatures.gtk = true;
    xwayland.enable = false;
    extraPackages = [ ];
  };
  services.dbus.enable = true;
  hardware.graphics.enable = true;
  hardware.sensor.iio.enable = true;
  services.greetd = {
    enable = true;
    restart = true;
    settings = {
      initial_session = {
        command = "${session}";
        user = "kiosk";
      };
      default_session = {
        command = "${session}";
        user = "kiosk";
        # greetd uses this fallback after an in-boot daemon restart. The
        # upstream greetd-greeter default has no PAM policy on this host.
        service = "greetd";
      };
    };
  };
  systemd.services.greetd.serviceConfig = {
    Restart = lib.mkForce "always";
    RestartSec = 3;
  };

  users.groups.kiosk = { };
  users.users.kiosk = {
    isNormalUser = true;
    description = "Cantonica wardrobe kiosk";
    group = "kiosk";
    home = "/home/kiosk";
    createHome = true;
    hashedPassword = "!";
  };
  fonts.packages = [
    pkgs.dejavu_fonts
    pkgs.liberation_ttf
    pkgs.nerd-fonts.symbols-only
  ];
  environment.systemPackages = [
    wifi
    keyboardControl
    rotation
    pkgs.grim
  ];
  environment.etc."cantonica/sway.conf".source = swayConfig;
  environment.etc."cantonica/waybar.json".source = barConfig;
  environment.etc."cantonica/waybar.css".source = ./kiosk/waybar.css;

  security.polkit.enable = true;
  security.polkit.extraConfig = ''
    polkit.addRule(function(action, subject) {
      if (subject.user !== "kiosk" ||
          action.id.indexOf("org.freedesktop.login1.") !== 0) {
        return;
      }
      var operation = action.id.slice("org.freedesktop.login1.".length);
      if (operation === "reboot" || operation === "reboot-multiple-sessions") {
        return subject.local && subject.active ? polkit.Result.YES : polkit.Result.NO;
      }
      if (/^(reboot|power-off|halt)(-|$)/.test(operation)) {
        return polkit.Result.NO;
      }
    });
    polkit.addRule(function(action, subject) {
      if (subject.user !== "kiosk" ||
          action.id.indexOf("org.freedesktop.NetworkManager.") !== 0) {
        return;
      }
      var allowed = [
        "org.freedesktop.NetworkManager.wifi.scan",
        "org.freedesktop.NetworkManager.network-control",
        "org.freedesktop.NetworkManager.settings.modify.own",
        "org.freedesktop.NetworkManager.enable-disable-wifi"
      ];
      if (subject.local && subject.active && allowed.indexOf(action.id) !== -1) {
        return polkit.Result.YES;
      }
      return polkit.Result.NO;
    });
  '';

  systemd.user.targets.cantonica-kiosk = {
    description = "Cantonica kiosk applications";
    partOf = [ "sway-session.target" ];
    unitConfig.ConditionUser = "kiosk";
  };
  systemd.user.services = {
    cantonica-browser = mkService "Cantonica wardrobe browser" "${browser}";
    cantonica-bar = mkService "Cantonica persistent device controls" "${pkgs.waybar}/bin/waybar --config ${barConfig} --style ${./kiosk/waybar.css}";
    cantonica-keyboard = mkService "Cantonica on-screen keyboard" "${keyboard}/bin/wvkbd-mobintl --hidden --auto -H 300 -L 300 --fn 'DejaVu Sans 20' --bg f5f1e9 --fg e8e8dd --text 272b27 --text-sp 272b27 --fg-sp d9dfcf --press 8d9b80";
    cantonica-wifi = mkService "Cantonica Wi-Fi recovery watcher" "${wifi}/bin/cantonica-wifi --watch";
    cantonica-rotation =
      (mkService "Cantonica automatic display rotation" "${rotation}/bin/cantonica-rotation daemon")
      // {
        after = [ "sway-session.target" ];
        partOf = [
          "cantonica-kiosk.target"
          "sway-session.target"
        ];
      };
    cantonica-reload = {
      description = "Reload the declared Cantonica compositor configuration";
      wantedBy = [ "cantonica-kiosk.target" ];
      partOf = [ "cantonica-kiosk.target" ];
      unitConfig.ConditionUser = "kiosk";
      restartTriggers = [ swayConfig ];
      serviceConfig = {
        Type = "oneshot";
        RemainAfterExit = true;
        ExecStart = "${config.programs.sway.package}/bin/swaymsg reload";
      };
    };
  };
}
