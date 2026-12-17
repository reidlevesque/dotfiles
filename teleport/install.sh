#!/bin/bash
#
# Install Teleport CLI tools (tsh) via mise, pinned to major version 18 to match
# nv-stg-hw.teleport.sh (18.x). Homebrew's teleport formula is 19.x and lacks
# macOS bottles.
set -euo pipefail

mise_bin="${MISE_INSTALL_PATH:-$HOME/.local/bin/mise}"
if command -v mise >/dev/null 2>&1; then
  mise_bin="$(command -v mise)"
fi

if [[ ! -x "$mise_bin" ]]; then
  echo "Skipping Teleport setup: mise is not installed."
  exit 0
fi

"$mise_bin" use --global "aqua:gravitational/teleport@18"
"$mise_bin" reshim
