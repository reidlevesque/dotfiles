#!/bin/bash
#
# Update Paseo.app from the Strainy fork's strainy branch at most once per
# weekday.
#
# launchd runs this at 12:00 on weekdays and at login; the sleepwatcher wake
# hook kicks it on wake. The first trigger of a weekday does the work, so
# opening the lid in the morning updates before agents start. Reinstalling
# quits Paseo, which stops its daemon, so the install waits until no agent
# is running.
#
# Usage: self-update.sh [--dry-run]
set -euo pipefail

repo_url="https://github.com/Strainy/paseo.git"
branch="strainy"
state_dir="${XDG_STATE_HOME:-$HOME/.local/state}/paseo-self-update"
src_dir="$HOME/.local/share/paseo-self-update/src"
paseo_home="$HOME/.paseo"
retry_interval=$((15 * 60))
retry_window=$((4 * 60 * 60))

dry_run=0
if [[ "${1:-}" == "--dry-run" ]]; then
  dry_run=1
elif [[ $# -ne 0 ]]; then
  echo "Usage: $0 [--dry-run]" >&2
  exit 2
fi

log() {
  echo "$(date '+%F %T') $*"
}

# Usage: notify <message> [log file to open on click]
notify() {
  if command -v terminal-notifier >/dev/null 2>&1; then
    local args=(-title "Paseo update" -message "$1" -group paseo-self-update)
    if [[ -n "${2:-}" ]]; then
      args+=(-open "file://$2")
    fi
    terminal-notifier "${args[@]}" >/dev/null 2>&1 || true
    return
  fi
  osascript - "$1" >/dev/null 2>&1 <<'APPLESCRIPT' || true
on run argv
  display notification (item 1 of argv) with title "Paseo update"
end run
APPLESCRIPT
}

# Prints the first error line of an install log, trimmed for a notification.
failure_reason() {
  local line
  line="$(grep -m1 -E '\*\*ERROR\*\*|npm error|[Ee]rror:' "$1" ||
    grep -v '^[[:space:]]*$' "$1" | tail -1 || true)"
  line="$(sed -E 's/^[[:space:]]+//; s/\*\*ERROR\*\* //' <<<"$line")"
  echo "${line:0:160}"
}

mark_checked() {
  if ((dry_run == 0)); then
    date +%F >"$state_dir/last-check"
  fi
}

mkdir -p "$state_dir"
today="$(date +%F)"

if ((dry_run == 0)); then
  if (($(date +%u) > 5)); then
    exit 0
  fi
  if [[ "$(cat "$state_dir/last-check" 2>/dev/null)" == "$today" ]]; then
    exit 0
  fi
fi

if [[ ! -d "$src_dir/.git" ]]; then
  log "Cloning $repo_url into $src_dir"
  mkdir -p "$(dirname "$src_dir")"
  git clone --quiet --branch "$branch" "$repo_url" "$src_dir"
fi

# The network is often not up yet right after wake.
fetched=0
for _ in {1..8}; do
  if GIT_TERMINAL_PROMPT=0 git -C "$src_dir" fetch --quiet origin "$branch"; then
    fetched=1
    break
  fi
  sleep 15
done
if ((fetched == 0)); then
  log "Fetch failed; will retry on the next trigger"
  exit 1
fi

target_sha="$(git -C "$src_dir" rev-parse "origin/$branch")"
installed_sha="$(cat "$state_dir/installed-sha" 2>/dev/null || true)"
if [[ "$target_sha" == "$installed_sha" ]]; then
  log "Up to date at ${target_sha:0:9}"
  mark_checked
  exit 0
fi

# Prints the number of running agents, or "unknown" when Paseo is running but
# its daemon cannot be queried.
running_agents() {
  if ! pgrep -ax Paseo >/dev/null 2>&1; then
    echo 0
    return
  fi
  local agents
  if ! agents="$(paseo ls -g --background --json --home "$paseo_home" 2>/dev/null)"; then
    echo unknown
    return
  fi
  jq '[.[] | select(.status == "running" or ((.backgroundWork.runningCount // 0) > 0))] | length' \
    <<<"$agents"
}

deadline=$(($(date +%s) + retry_window))
while true; do
  busy="$(running_agents)"
  if [[ "$busy" == 0 ]]; then
    break
  fi
  if ((dry_run == 1)); then
    log "Dry run: would install ${target_sha:0:9} once no agents are running (now: $busy)"
    exit 0
  fi
  if (($(date +%s) + retry_interval > deadline)); then
    log "Deferred ${target_sha:0:9}: agents still running ($busy); will retry on the next trigger"
    notify "Update ${target_sha:0:9} deferred: agents are running."
    exit 0
  fi
  log "Waiting: $busy agents running"
  sleep "$retry_interval"
done

if ((dry_run == 1)); then
  log "Dry run: would install ${target_sha:0:9} (installed: ${installed_sha:0:9})"
  exit 0
fi

# strainy is rebased onto upstream regularly, so a fast-forward pull fails.
# This checkout is owned by the updater; a hard reset is the pull.
git -C "$src_dir" checkout --quiet --force -B "$branch" "origin/$branch"
git -C "$src_dir" clean --quiet -fd

log_dir="$state_dir/logs"
mkdir -p "$log_dir"
install_log="$log_dir/install-$(date +%Y%m%d-%H%M%S)-${target_sha:0:9}.log"
: >"$install_log"
ln -sfn "$install_log" "$state_dir/last-install.log"
# Keep the ten newest run logs. The names contain no spaces.
# shellcheck disable=SC2012
ls -1t "$log_dir"/install-*.log | tail -n +11 | xargs rm -f --
log "Installing ${target_sha:0:9}; log: $install_log"

# set -e does not apply inside a function called as an if condition, so each
# step returns on failure.
install() {
  cd "$src_dir" || return
  mise trust --quiet "$src_dir/.mise.toml" || return
  # postinstall-patches deletes a package whose patch no longer applies and
  # asks for another npm install, which reinstalls it clean and patches it.
  if ! mise run deps; then
    echo "> npm install failed; retrying once"
    mise run deps || return
  fi
  mise run install:macos
}

if install >"$install_log" 2>&1; then
  echo "$target_sha" >"$state_dir/installed-sha"
  mark_checked
  log "Installed ${target_sha:0:9}"
  notify "Installed ${target_sha:0:9}." "$install_log"
else
  # One attempt per day, so a broken build does not reinstall on every wake.
  mark_checked
  reason="$(failure_reason "$install_log")"
  log "Install failed: $reason"
  notify "Install of ${target_sha:0:9} failed: $reason" "$install_log"
  exit 1
fi
