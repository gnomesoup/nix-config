# Resolve the exact clients and configuration used by the declared host.
{ cantonica }:
let
  c = cantonica.config;
  p = cantonica.pkgs;
in
{
  sway = toString c.programs.sway.package;
  chromium = toString p.chromium;
  browser = c.systemd.user.services.cantonica-browser.serviceConfig.ExecStart;
  bar = c.systemd.user.services.cantonica-bar.serviceConfig.ExecStart;
  keyboard = c.systemd.user.services.cantonica-keyboard.serviceConfig.ExecStart;
  wifi = c.systemd.user.services.cantonica-wifi.serviceConfig.ExecStart;
  swayConfig = toString c.environment.etc."cantonica/sway.conf".source;
  dbus = toString p.dbus;
  grim = toString p.grim;
  python = toString p.python3;
}
