# Interface: pkgs.callPackage ./wifi/package.nix { }; executable: cantonica-wifi.
{
  lib,
  stdenvNoCC,
  python3,
  gtk3,
  networkmanager,
  gobject-introspection,
  wrapGAppsHook3,
  makeWrapper,
  procps,
  xvfb-run,
  dbus,
}:
let
  python = python3.withPackages (ps: [ ps.pygobject3 ]);
in
stdenvNoCC.mkDerivation {
  pname = "cantonica-wifi";
  version = "1.0";
  src = lib.cleanSourceWith {
    src = ./.;
    filter =
      path: type:
      (type == "directory" && baseNameOf path != "__pycache__")
      || lib.hasSuffix ".py" path
      || lib.hasSuffix ".nix" path
      || lib.hasSuffix ".md" path;
  };
  nativeBuildInputs = [
    wrapGAppsHook3
    makeWrapper
    gobject-introspection
  ];
  buildInputs = [
    gtk3
    networkmanager
  ];
  dontWrapGApps = true;
  doCheck = true;
  checkPhase = ''
    export HOME=$TMPDIR/test-home
    mkdir -p "$HOME"
    export GSETTINGS_BACKEND=memory NO_AT_BRIDGE=1 GDK_BACKEND=x11
    export PYTHONWARNINGS='ignore::DeprecationWarning:gi.events'
    ${dbus}/bin/dbus-run-session --config-file=${dbus}/share/dbus-1/session.conf -- ${xvfb-run}/bin/xvfb-run -a ${python}/bin/python -m unittest discover -v
    ${python}/bin/python -m py_compile app.py policy.py
  '';
  installPhase = ''
    mkdir -p $out/lib/cantonica-wifi $out/bin
    cp app.py policy.py $out/lib/cantonica-wifi/
  '';
  postFixup = ''
    makeWrapper ${python}/bin/python $out/bin/cantonica-wifi \
      --add-flags "$out/lib/cantonica-wifi/app.py" \
      --set CANTONICA_PKILL ${procps}/bin/pkill \
      "''${gappsWrapperArgs[@]}"
  '';
  doInstallCheck = true;
  installCheckPhase = ''
    export DBUS_SYSTEM_BUS_ADDRESS="unix:path=$TMPDIR/absent-system-bus"
    ${dbus}/bin/dbus-run-session --config-file=${dbus}/share/dbus-1/session.conf -- ${xvfb-run}/bin/xvfb-run -a ${python}/bin/python verify_package.py $out/bin/cantonica-wifi
  '';
  meta = {
    description = "Touch-first local NetworkManager Wi-Fi chooser and recovery watcher";
    platforms = lib.platforms.linux;
    mainProgram = "cantonica-wifi";
  };
}
