{ python3, wvkbd }:

# Backport the proposed upstream fix without changing other hosts or flake inputs.
wvkbd.overrideAttrs (old: {
  patches = (old.patches or [ ]) ++ [
    ./wvkbd-reentrancy.patch
    ./wvkbd-touch-controls.patch
  ];
  nativeBuildInputs = (old.nativeBuildInputs or [ ]) ++ [ python3 ];
  postPatch = (old.postPatch or "") + ''
    cp ${./layout.cantonica.h} layout.mobintl.h
    cp ${./config.cantonica.h} config.mobintl.h
    export PYTHONDONTWRITEBYTECODE=1
    WVKBD_SOURCE="$PWD/main.c" ${python3}/bin/python3 ${./keyboard_lifecycle_test.py} -v
    WVKBD_DIRECTORY="$PWD" WVKBD_LAYOUT_JSON="$TMPDIR/cantonica-keyboard-layout.json" \
      ${python3}/bin/python3 ${./keyboard_layout_test.py} -v
  '';
  postInstall = (old.postInstall or "") + ''
    mkdir -p "$out/share/cantonica-keyboard"
    cp "$TMPDIR/cantonica-keyboard-layout.json" "$out/share/cantonica-keyboard/layout.json"
  '';
})
