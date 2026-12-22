#!/usr/bin/env bash
# Local administrator recovery only; does not rebuild or change sudo policy.
set -euo pipefail
if [[ $# != 0 || "$(hostname)" != cantonica || "$(id -u)" != 0 ]]; then
  echo 'Run without arguments, using sudo bash, on Cantonica only.' >&2
  exit 1
fi
now=$(date -u +%Y%m%d%H%M%S)
if [[ ! "$now" =~ ^[0-9]{14}$ || "$now" < 20261222000000 || "$now" > 20261223045959 ]]; then
  echo 'Refusing: clock is invalid or outside the approved access window.' >&2
  exit 1
fi
key="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)/temporary-ssh-key.pub"
ssh-keygen -lf "$key" >/dev/null
install -o root -g root -m 0444 -T "$key" /etc/ssh/authorized_keys.d/inigo
echo 'Replacement key installed. Host fingerprint:'
ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
