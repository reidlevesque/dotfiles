# Reid's dotfiles

A minimal, carefully maintained collection of dotfiles for macOS. My philosophy is to delete unnecessary configurations as often as possible to keep things simple and maintainable.

## Overview

These dotfiles help configure:

- zsh with plugins (via oh-my-zsh)
- git configuration
- Homebrew packages and applications
- macOS preferences
- vim, SSH, Docker, and other development tools
- iTerm2 and Cursor editor settings
- direnv for environment management
- 1Password SSH agent integration for SSH and git commit signing

## Prerequisites

- Homebrew: `/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"`
- Oh My Zsh: `sh -c "$(curl -fsSL https://raw.githubusercontent.com/ohmyzsh/ohmyzsh/master/tools/install.sh)"`
- Oh My Zsh plugins:
  - `git clone https://github.com/zsh-users/zsh-autosuggestions ${ZSH_CUSTOM:-~/.oh-my-zsh/custom}/plugins/zsh-autosuggestions`
  - `git clone https://github.com/zsh-users/zsh-syntax-highlighting.git ${ZSH_CUSTOM:-~/.oh-my-zsh/custom}/plugins/zsh-syntax-highlighting`

## Installation

```bash
git clone git@github.com:reidlevesque/dotfiles.git ~/.dotfiles
cd ~/.dotfiles
./bootstrap.sh
```

The installation process:

1. Creates symlinks for all `*.symlink` files into your home directory
2. Installs Homebrew packages defined in the Brewfile
3. Runs topic-specific installers for additional setup

### Daily updates

The `autoupdate` topic runs `git pull --no-rebase --ff-only` and then
`./install.sh` once a day.

- Linux: a systemd user timer that runs at 01:10 America/New_York, shortly
  before the Paseo updater's window. Check it with
  `journalctl --user -u dotfiles-update`. A failed run triggers
  `dotfiles-update-notify.service`, which sends a DM through `slack --user`
  to the current Unix username. The `slack` command must be installed and
  authenticated for unattended use. To use a different recipient, set
  `Environment=DOTFILES_SLACK_USER=<username>` in a user override for
  `dotfiles-update-notify.service`. Notification failures are visible in
  `journalctl --user -u dotfiles-update-notify`. Raw installer logs stay local.
- macOS: a LaunchAgent that checks every hour and at login. It runs when the
  last successful update is more than 20 hours old. The output of the last run
  is in `~/.local/state/dotfiles-update/last-run.log`.

On macOS, `claude/install.sh` installs or updates native Claude Code to the
latest release through Anthropic's installer. It keeps the binary at
`~/.local/bin/claude`. Linux uses the
`claude-code@latest` Homebrew cask.

## Structure

The repository follows a modular approach:

- `bootstrap.sh`: Main entry point that runs `install.sh` with `caffeinate` to prevent sleep
- `install.sh`: Creates symlinks and runs all topic-specific installers
- `Brewfile`: Defines all Homebrew packages, casks, and fonts to install
- `topic/`: Directories for each tool or area of configuration
  - `topic/*.zsh`: Files loaded into your zsh environment
  - `topic/path.zsh`: Loaded first to set up $PATH
  - `topic/completion.zsh`: Loaded last to set up autocompletion
  - `topic/*.symlink`: Files that get symlinked to your $HOME (e.g., `zsh/zshrc.symlink` → `~/.zshrc`)
  - `topic/install.sh`: Topic-specific installation scripts
- `bin/`: Executables that are added to your $PATH

## 1Password / Git Integration

- SSH agent configuration uses the 1Password SSH agent for secure key management
- Git commit signing is configured to use 1Password's SSH signing capabilities
- Multiple git identities can be managed with the `git-assume` function

For detailed documentation on the Git identity management system, see [git/README.md](git/README.md).

## Customizing

To add your own configurations:

1. Create a new directory for your topic
2. Add `.zsh` files for zsh configuration
3. Add `.symlink` files that should be linked to your home directory
4. Create an `install.sh` script if additional setup is needed

## Updating

```bash
cd ~/.dotfiles
git pull
./bootstrap.sh
```

## Thanks to…
- [lox's dotfiles](https://github.com/lox/dotfiles)

## TODO

- [ ] Add install.sh to sleepwatcher
- [ ] Add install.sh to iterm
- [ ] Add install.sh to KeyBindings
