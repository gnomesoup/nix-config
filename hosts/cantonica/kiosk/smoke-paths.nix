# Resolve the exact clients and configuration used by the declared host.
{ cantonica }:
let
  c = cantonica.config;
  p = cantonica.pkgs;
  keyboard = p.callPackage ./keyboard.nix { };
  rotation = p.callPackage ./rotation/package.nix { };
  pointerHolder =
    p.runCommand "cantonica-test-pointer"
      {
        nativeBuildInputs = [
          p.pkg-config
          p.wayland-scanner
          p.stdenv.cc
        ];
        buildInputs = [ p.wayland ];
      }
      ''
        protocol=${p.wlrctl.src}/protocol/wlr-virtual-pointer-unstable-v1.xml
        wayland-scanner client-header "$protocol" virtual-pointer.h
        wayland-scanner private-code "$protocol" virtual-pointer.c
        $CC -I. ${./pointer-holder.c} virtual-pointer.c \
          $(pkg-config --cflags --libs wayland-client) -o "$out"
      '';
in
{
  sway = toString c.programs.sway.package;
  chromium = toString p.chromium;
  browser = c.systemd.user.services.cantonica-browser.serviceConfig.ExecStart;
  bar = c.systemd.user.services.cantonica-bar.serviceConfig.ExecStart;
  keyboard = c.systemd.user.services.cantonica-keyboard.serviceConfig.ExecStart;
  keyboardData = "${keyboard}/share/cantonica-keyboard/layout.json";
  rotation = "${rotation}/bin/cantonica-rotation";
  wlrctl = toString p.wlrctl;
  pointerHolder = toString pointerHolder;
  wifi = c.systemd.user.services.cantonica-wifi.serviceConfig.ExecStart;
  swayConfig = toString c.environment.etc."cantonica/sway.conf".source;
  dbus = toString p.dbus;
  grim = toString p.grim;
  python = toString p.python3;
}
