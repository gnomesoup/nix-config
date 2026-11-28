{
  lib,
  stdenvNoCC,
  makeWrapper,
  python3,
  himalaya,
}:

stdenvNoCC.mkDerivation {
  pname = "inigo-carved-case-watch";
  version = "1.0.0";

  src = lib.fileset.toSource {
    root = ./.;
    fileset = lib.fileset.unions [
      ./watch.py
      ./test_watch.py
    ];
  };

  nativeBuildInputs = [ makeWrapper ];
  nativeCheckInputs = [ python3 ];
  doCheck = true;
  checkPhase = ''
    runHook preCheck
    export HOME="$TMPDIR/check-home"
    export HERMES_HOME="$HOME/.hermes"
    export PYTHONDONTWRITEBYTECODE=1
    mkdir -p "$HOME"
    makeWrapper ${python3}/bin/python3 "$TMPDIR/check-launcher" \
      --add-flags "$PWD/watch.py" \
      --prefix PATH : ${lib.makeBinPath [ himalaya ]}
    export CARVED_WATCH_LAUNCHER="$TMPDIR/check-launcher"
    ${python3}/bin/python3 -m unittest discover -v
    runHook postCheck
  '';

  installPhase = ''
    runHook preInstall
    mkdir -p "$out/lib/inigo-carved-case-watch" "$out/bin"
    cp watch.py test_watch.py "$out/lib/inigo-carved-case-watch/"
    makeWrapper ${python3}/bin/python3 "$out/bin/inigo-carved-case-watch" \
      --add-flags "$out/lib/inigo-carved-case-watch/watch.py" \
      --prefix PATH : ${lib.makeBinPath [ himalaya ]}
    runHook postInstall
  '';

  doInstallCheck = true;
  installCheckPhase = ''
    runHook preInstallCheck
    export CARVED_WATCH_SOURCE="$out/lib/inigo-carved-case-watch/watch.py"
    export CARVED_WATCH_LAUNCHER="$out/bin/inigo-carved-case-watch"
    ${python3}/bin/python3 -m unittest discover \
      -s "$out/lib/inigo-carved-case-watch" -v
    runHook postInstallCheck
  '';

  meta = {
    description = "Deterministic Carved case availability email watcher";
    mainProgram = "inigo-carved-case-watch";
    platforms = lib.platforms.linux;
  };
}
