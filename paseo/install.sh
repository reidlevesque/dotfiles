#!/bin/bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
settings_dir="${PASEO_HOME:-$HOME/.paseo}/plugin-state/paseo-review"

mkdir -p "$settings_dir"
ln -sfnv "$SCRIPT_DIR/review-settings.json" "$settings_dir/settings.json"

install_self_update_agent() {
  local label="com.user.paseo-self-update"
  local domain plist rendered
  local stamp="${XDG_STATE_HOME:-$HOME/.local/state}/paseo-self-update/last-check"

  domain="gui/$(id -u)"
  plist="$HOME/Library/LaunchAgents/$label.plist"
  rendered="$(sed -e "s|@DOTFILES@|$(dirname "$SCRIPT_DIR")|g" -e "s|@HOME@|$HOME|g" \
    "$SCRIPT_DIR/$label.plist")"

  # Loading the agent runs it. Count today as checked so installing the agent
  # does not quit Paseo and stop its daemon right away.
  if [[ ! -f "$stamp" ]]; then
    mkdir -p "$(dirname "$stamp")"
    date +%F >"$stamp"
  fi

  if [[ -f "$plist" && "$(cat "$plist")" == "$rendered" ]] &&
    launchctl print "$domain/$label" >/dev/null 2>&1; then
    return
  fi

  mkdir -p "$(dirname "$plist")"
  printf '%s\n' "$rendered" >"$plist"

  # Booting out a running job would kill an install in progress.
  if grep -q "state = running" < <(launchctl print "$domain/$label" 2>/dev/null); then
    echo "Updated $plist; launchd loads it at next login."
    return
  fi

  launchctl bootout "$domain/$label" 2>/dev/null || true
  launchctl bootstrap "$domain" "$plist"
  echo "Loaded LaunchAgent $label"
}

# The Linux updater is self-update-linux.sh, run by a systemd user timer. The
# links keep the installed files identical to the tracked ones.
install_self_update_timer() {
  local unit_dir="$HOME/.config/systemd/user"
  local unit

  if ! command -v systemctl >/dev/null 2>&1; then
    echo "Skipping Paseo self-update: systemctl is not available." >&2
    return
  fi

  # The updater replaces an installed daemon and cannot install the first one.
  if ! command -v paseo >/dev/null 2>&1; then
    echo "Skipping Paseo self-update: paseo is not installed." >&2
    return
  fi

  mkdir -p "$HOME/.local/bin" "$unit_dir"
  ln -sfnv "$SCRIPT_DIR/self-update-linux.sh" "$HOME/.local/bin/paseo-self-update"
  for unit in paseo-self-update.service paseo-self-update.timer; do
    ln -sfnv "$SCRIPT_DIR/$unit" "$unit_dir/$unit"
  done

  # This starts the timer and not the service, so no update runs now.
  systemctl --user daemon-reload
  systemctl --user enable --now paseo-self-update.timer
}

case "$(uname)" in
  Linux) install_self_update_timer ;;
  Darwin) install_self_update_agent ;;
esac
