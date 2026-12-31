#!/usr/bin/env bash
# Update the local Paseo daemon to origin/strainy of the Strainy fork.
#
# Runs from a dedicated checkout that this script resets hard, so never point
# it at a checkout agents work in. The daemon is only replaced when no agent is
# running, because replacing it kills running agents.
#
# With no new commit, the daemon is still replaced when the node binary that it
# runs from is gone. Homebrew replaces node on an upgrade, and the daemon starts
# its helpers by the old path, so it cannot start one until it is restarted.
#
# Usage: paseo-self-update [--dry-run]
# Test:  python3 paseo/test_self_update_linux.py

set -euo pipefail

# Put personal wrappers first and preserve the inherited PATH. The systemd user manager lacks
# Homebrew, mise and Nix. Prefer Homebrew for the installed npm prefix.
export PATH="$HOME/bin:/home/linuxbrew/.linuxbrew/bin:$HOME/.local/bin:/nix/var/nix/profiles/default/bin:$PATH"
export MISE_DISABLE_TOOLS="node,rust,java,android-sdk"
export MISE_AUTO_INSTALL=false
export MISE_TASK_RUN_AUTO_INSTALL=false
export MISE_YES=1

state_dir="$HOME/.local/share/paseo-update"
src_dir="$state_dir/src"
sha_file="$state_dir/installed-sha"
lock_file="$state_dir/lock"
branch="strainy"
# A private shell file that sets PASEO_PASSWORD, kept out of every repository.
password_file="$HOME/.secrets/paseo"

dry_run=0
case "${1:-}" in
  "") ;;
  --dry-run) dry_run=1 ;;
  -h | --help)
    sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'
    exit 0
    ;;
  *)
    echo "Unknown argument: $1" >&2
    exit 2
    ;;
esac

log() {
  if ((dry_run)); then
    echo "[dry-run] $*"
  else
    echo "$*"
  fi
}

# The installer refuses to replace a daemon that has a password unless
# PASEO_PASSWORD holds that password. It starts the new daemon with the
# variable set, so from then on the password is managed here and not in the
# app. Without the file the installer runs as before and reports what it needs.
load_daemon_password() {
  if [[ ! -r "$password_file" ]]; then
    log "no daemon password file at $password_file"
    return 0
  fi
  # shellcheck source=/dev/null
  . "$password_file"
  # The file was written with the name misspelt, without the final D. Accept
  # both spellings so that correcting the file does not break the update.
  if [[ -z "${PASEO_PASSWORD:-}" && -n "${PASEO_PASSWOR:-}" ]]; then
    PASEO_PASSWORD="$PASEO_PASSWOR"
  fi
  unset PASEO_PASSWOR
  if [[ -z "${PASEO_PASSWORD:-}" ]]; then
    log "error: $password_file does not set PASEO_PASSWORD"
    return 1
  fi
  export PASEO_PASSWORD
  log "daemon password loaded from $password_file"
}

# Set daemon_binary to "gone" when the supervisor or the daemon runs from a
# file that was deleted, to "present" when both files exist, and to "unknown"
# when no daemon could be read. The kernel marks a deleted file by the suffix
# " (deleted)" on the target of /proc/<pid>/exe.
check_daemon_binary() {
  local status_json role pid exe
  local present=()
  local gone=()

  daemon_binary="unknown"
  if ! status_json="$(paseo daemon status --json 2>/dev/null)"; then
    log "daemon binary not checked: paseo daemon status failed"
    return 0
  fi

  while read -r role pid; do
    [[ -n "$pid" ]] || continue
    # A process that ended since the status was read has no binary to check.
    exe="$(readlink "/proc/$pid/exe" 2>/dev/null)" || continue
    if [[ "$exe" == *" (deleted)" ]]; then
      gone+=("$role $pid runs from $exe")
    else
      present+=("$role $pid")
    fi
  done < <(jq -r '"supervisor \(.pid // "")", "daemon \(.workerPid // "")"' <<<"$status_json")

  if ((${#gone[@]} > 0)); then
    daemon_binary="gone"
    log "daemon binary gone: $(join_list "${gone[@]}")"
  elif ((${#present[@]} > 0)); then
    daemon_binary="present"
    log "daemon binary present: $(join_list "${present[@]}")"
  else
    log "daemon binary not checked: no daemon is running"
  fi
}

join_list() {
  local joined
  printf -v joined '%s, ' "$@"
  printf '%s' "${joined%, }"
}

if [[ ! -d "$src_dir/.git" ]]; then
  log "cloning https://github.com/Strainy/paseo.git into $src_dir"
  git clone --branch "$branch" https://github.com/Strainy/paseo.git "$src_dir"
  (cd "$src_dir" && mise trust)
fi

exec 9>"$lock_file"
if ! flock --nonblock 9; then
  log "another update holds $lock_file; exiting"
  exit 0
fi

git -C "$src_dir" fetch --quiet origin "$branch"
target_sha="$(git -C "$src_dir" rev-parse "refs/remotes/origin/$branch")"
installed_sha="$(cat "$sha_file" 2>/dev/null || echo none)"
log "origin/$branch=$target_sha installed=$installed_sha"

binary_gone=0
if [[ "$target_sha" == "$installed_sha" ]]; then
  check_daemon_binary
  if [[ "$daemon_binary" != "gone" ]]; then
    log "up to date"
    exit 0
  fi
  binary_gone=1
fi

if ! agents_json="$(paseo ls --global --background --json)"; then
  log "error: paseo ls failed; not updating"
  exit 1
fi
busy="$(jq '[.[] | select(.status == "running" or .status == "initializing")] | length' <<<"$agents_json")"
if ((busy > 0)); then
  if ((binary_gone)); then
    log "daemon binary gone: restart deferred, $busy agents running"
  else
    log "deferred: $busy agents running"
  fi
  exit 0
fi
log "no agents running"

# Loaded this late so that only the installer and what it starts see it.
load_daemon_password

if ((dry_run)); then
  if ((binary_gone)); then
    log "would restart the daemon, because its binary is gone"
  fi
  log "would reset $src_dir to $target_sha"
  log "would run: mise run install:local-daemon (in $src_dir)"
  log "would record $target_sha in $sha_file"
  exit 0
fi

log "resetting $src_dir to $target_sha"
git -C "$src_dir" reset --hard --quiet "$target_sha"
git -C "$src_dir" clean -fd --quiet

# The installer is also what restarts a daemon whose binary is gone. It stops
# and starts the daemon from this systemd unit and is known to work there, so
# the build that it repeats is the price of one tested path.
log "running mise run install:local-daemon"
(cd "$src_dir" && mise run install:local-daemon)

printf '%s\n' "$target_sha" >"$sha_file.tmp"
mv "$sha_file.tmp" "$sha_file"
log "installed $target_sha"

if ((binary_gone)); then
  log "daemon binary gone: restarted the daemon"
fi
