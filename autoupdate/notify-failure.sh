#!/bin/bash
set -euo pipefail

# On a host that runs the Automation watch, failures go to the Linear queue:
# the watch reads this unit's result every morning. Sending a Slack DM as well
# would report one failure in two places.
if [[ -x "$HOME/dev/schedules/automations/automations.py" ]]; then
  echo "The Automation watch reports this failure; no Slack DM sent."
  exit 0
fi

recipient="${DOTFILES_SLACK_USER:-$(id -un)}"
host="$(hostname -s)"
status="$(systemctl --user show dotfiles-update.service \
  --property=Result --property=ExecMainStatus --property=ExecMainExitTimestamp)"

# Keep raw logs local: installer output can contain credentials or private data.
message="Dotfiles update failed on $host.

$status

Check the logs on $host:
journalctl --user -u dotfiles-update.service -n 80 --no-pager"

slack --user "$recipient" --message "$message"
printf 'Sent dotfiles update failure notification to %s.\n' "$recipient"
