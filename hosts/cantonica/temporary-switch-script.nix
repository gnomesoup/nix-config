# Test fixtures substitute commands at build time, never through runtime input.
{
  dateCommand,
  envCommand,
  rebuildCommand,
  safePath,
}:

''
  set -euo pipefail
  export LC_ALL=C

  if [ "$#" -ne 0 ]; then
    printf '%s\n' 'cantonica-switch accepts no arguments.' >&2
    exit 64
  fi

  now="$(${envCommand} -i LC_ALL=C ${dateCommand} -u +%Y%m%d%H%M%SZ)"
  if [[ ! "$now" =~ ^[0-9]{14}Z$ ]]; then
    printf '%s\n' 'Cannot verify temporary access expiry.' >&2
    exit 77
  fi
  if [[ ! "$now" < "20261223050000Z" ]]; then
    printf '%s\n' 'Temporary Cantonica switching permission has expired.' >&2
    exit 77
  fi

  exec ${envCommand} -i HOME=/root USER=root LOGNAME=root LC_ALL=C \
    PATH='${safePath}' NIX_CONFIG='experimental-features = nix-command flakes' \
    ${rebuildCommand} switch --no-reexec --refresh \
    --flake github:gnomesoup/nix-config/main#cantonica \
    --no-write-lock-file --max-jobs 1 --cores 2
''
