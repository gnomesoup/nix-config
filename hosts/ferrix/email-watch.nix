{ pkgs, ... }:

let
  unitCheck = pkgs.runCommand "inigo-email-watch-check" { } ''
    mkdir source
    cp ${./email-watch}/*.py source/
    chmod -R u+w source
    export PYTHONDONTWRITEBYTECODE=1
    export TMPDIR="$PWD/tmp"
    mkdir -p "$TMPDIR"
    ${pkgs.python3}/bin/python3 -B -m unittest discover -s source -p 'test*.py' -v
    touch "$out"
  '';
in
{
  services.hermes-agent.hermesHomeFiles = {
    "scripts/email-watch.py" = ./email-watch/email-watch.py;
    "scripts/email_reader.py" = ./email-watch/email_reader.py;
  };

  system.build.inigoEmailWatchCheck = unitCheck;
  system.checks = [ unitCheck ];
}
