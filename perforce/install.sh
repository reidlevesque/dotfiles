#!/bin/bash
#
# Install the Perforce command-line client (p4) on Debian and Ubuntu.
# macOS gets p4 from the Homebrew cask in Brewfile.Darwin.
set -euo pipefail

if command -v p4 >/dev/null 2>&1; then
  exit 0
fi

if [[ "$(uname)" != "Linux" ]] || ! command -v apt-get >/dev/null 2>&1; then
  echo "Skipping Perforce setup: apt-get is not available."
  exit 0
fi

# Fingerprint of the Perforce package signing key.
key_fingerprint="E58131C0AEA7B082C6DC4C937123CB760FF18869"
keyring="/usr/share/keyrings/perforce.gpg"
source_list="/etc/apt/sources.list.d/perforce.list"

# shellcheck disable=SC1091
. /etc/os-release
repo="https://package.perforce.com/apt/$ID"

if ! curl -fsSL -o /dev/null "$repo/dists/$VERSION_CODENAME/Release"; then
  echo "Skipping Perforce setup: no Perforce packages for $ID $VERSION_CODENAME."
  exit 0
fi

tmp_dir="$(mktemp -d)"
trap 'rm -rf "$tmp_dir"' EXIT

curl -fsSL -o "$tmp_dir/perforce.pubkey" https://package.perforce.com/perforce.pubkey
actual_fingerprint="$(
  gpg --show-keys --with-colons "$tmp_dir/perforce.pubkey" |
    awk -F: '$1 == "fpr" { print $10; exit }'
)"
if [[ "$actual_fingerprint" != "$key_fingerprint" ]]; then
  echo "Perforce signing key has fingerprint $actual_fingerprint;" \
    "expected $key_fingerprint." >&2
  exit 1
fi

echo "> Installing Perforce command-line client"
gpg --dearmor -o "$tmp_dir/perforce.gpg" "$tmp_dir/perforce.pubkey"
sudo install -m 0644 "$tmp_dir/perforce.gpg" "$keyring"
echo "deb [signed-by=$keyring] $repo $VERSION_CODENAME release" |
  sudo tee "$source_list" >/dev/null

# Refresh only the Perforce source.
sudo apt-get update \
  -o Dir::Etc::sourcelist="$source_list" \
  -o Dir::Etc::sourceparts="-" \
  -o APT::Get::List-Cleanup="0"
sudo apt-get install -y p4-cli
