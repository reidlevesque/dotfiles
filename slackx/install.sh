#!/usr/bin/env bash
# Install slackx, my Slack CLI, from its own clone.
set -euo pipefail

repo_url="https://gitlab-master.nvidia.com/rlevesque/slackx.git"
repo_path="$HOME/dev/gitlab-master/rlevesque/slackx"

if [[ ! -d "$repo_path/.git" ]]; then
  mkdir -p "$(dirname "$repo_path")"
  # The host needs NVIDIA access, so a machine without it skips this tool.
  if ! GIT_TERMINAL_PROMPT=0 git clone --quiet "$repo_url" "$repo_path"; then
    echo "slackx: could not clone $repo_url; skipping" >&2
    exit 0
  fi
elif ! GIT_TERMINAL_PROMPT=0 git -C "$repo_path" pull --quiet --ff-only; then
  echo "slackx: could not update $repo_path; using the existing checkout" >&2
fi

"$repo_path/scripts/install.sh"
