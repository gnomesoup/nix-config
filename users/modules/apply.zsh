__apply_nix_config() (
  emulate -L zsh

  local platform="$1" branch changes head fetched host rebuild
  shift
  if (( $# > 1 )) || { (( $# == 1 )) && [[ "$1" != --show-trace ]]; }; then
    print -u2 'Usage: apply [--show-trace]'
    return 2
  fi
  builtin cd -P -- "$HOME/nix-config" || return

  if [[ "$(command git rev-parse --show-toplevel)" != "$PWD" ]]; then
    print -u2 'apply: ~/nix-config is not the root of a Git worktree'
    return 1
  fi
  branch=$(command git symbolic-ref --quiet HEAD)
  if [[ "$branch" != refs/heads/main ]]; then
    print -u2 'apply: switch your nix-config checkout to main first'
    return 1
  fi
  changes=$(command git status --porcelain --untracked-files=normal) || return
  if [[ -n "$changes" ]]; then
    print -u2 'apply: nix-config has local changes; nothing pulled or switched'
    return 1
  fi

  command git pull --ff-only --no-rebase --no-autostash origin main || return
  head=$(command git rev-parse HEAD) || return
  fetched=$(command git rev-parse FETCH_HEAD) || return
  changes=$(command git status --porcelain --untracked-files=normal) || return
  if [[ "$head" != "$fetched" || -n "$changes" ]]; then
    print -u2 'apply: checkout does not match the fetched origin/main; nothing switched'
    return 1
  fi

  case "$platform" in
    darwin) host=$(scutil --get LocalHostName) || return; rebuild=darwin-rebuild ;;
    nixos) host=$(hostname) || return; rebuild=nixos-rebuild ;;
    *) return 2 ;;
  esac
  [[ -n "$host" ]] || return 1
  # Use the checked commit even if the checkout changes during the sudo prompt.
  sudo "$rebuild" switch --flake "git+file:.?ref=refs/heads/main&rev=$head#$host" "$@"
)
