# pkgs.callPackage ./rotation/package.nix { }
{
  lib,
  stdenvNoCC,
  python3,
  sway,
  makeWrapper,
  dbus,
}:
let
  python = python3.withPackages (ps: [ ps.pygobject3 ]);
in
stdenvNoCC.mkDerivation {
  pname = "cantonica-rotation";
  version = "1.0";
  src = lib.cleanSourceWith {
    src = ./.;
    filter = path: type: type != "directory" && lib.hasSuffix ".py" path;
  };
  nativeBuildInputs = [ makeWrapper ];
  doCheck = true;
  checkPhase = ''
    runHook preCheck
    ${python}/bin/python -B -m unittest discover -v
    ${python}/bin/python -B -c 'from gi.repository import Gio, GLib; assert Gio.DBusProxy; assert GLib.MainLoop'
    runHook postCheck
  '';
  installPhase = ''
    runHook preInstall
    mkdir -p $out/bin $out/lib/cantonica-rotation
    cp app.py rotation.py runtime.py $out/lib/cantonica-rotation/
    makeWrapper ${python}/bin/python $out/bin/cantonica-rotation \
      --add-flags "-B $out/lib/cantonica-rotation/app.py" \
      --set CANTONICA_SWAYMSG ${sway}/bin/swaymsg
    runHook postInstall
  '';
  doInstallCheck = true;
  installCheckPhase = ''
    export XDG_RUNTIME_DIR=$TMPDIR/rotation-runtime
    mkdir -m 700 "$XDG_RUNTIME_DIR"
    $out/bin/cantonica-rotation --help
    $out/bin/cantonica-rotation status
    ${dbus}/bin/dbus-run-session --dbus-daemon=${dbus}/bin/dbus-daemon --config-file=${dbus}/share/dbus-1/session.conf -- \
      ${python}/bin/python -B verify_runtime.py $out/bin/cantonica-rotation
  '';
  meta = {
    description = "SensorProxy-driven touchscreen kiosk rotation and lock status";
    platforms = lib.platforms.linux;
    mainProgram = "cantonica-rotation";
  };
}
