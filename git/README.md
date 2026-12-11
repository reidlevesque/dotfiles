# Git

The top-level `install.sh` links every `*.symlink` file into the home
directory, so `gitconfig.symlink` becomes `~/.gitconfig` and
`gitignore.symlink` becomes `~/.gitignore`.

## Identities and signing

`gitconfig.symlink` sets no identity of its own (`user.useConfigOnly = true`).
`includeIf "hasconfig:remote.*.url:…"` rules pick one by remote host:

- `github.gitconfig`: GitHub no-reply email, SSH commit signing through
  `helpers/signing-key.sh`
- `gitlab.nvidia.gitconfig`: NVIDIA email for `gitlab-master.nvidia.com`
- `gitlab.groq.gitconfig`: Groq email for `git.groq.io`

A repository with no matching remote can't commit until you add a remote or set
`user.name` and `user.email` in it. Machine-specific settings go in
`~/.gitconfig.local`, which is included last and ignored when it doesn't exist.

## Helpers

Aliases in `gitconfig.symlink` run the scripts in `helpers/`:

- `git up`: update the default branch
- `git pr`: open a GitHub pull request or GitLab merge request
- `git mr`: create a merge request on the remote host for groq-monorepo
- `git wt`: wrap `git worktree` with an improved `add`

`helpers/ssh-keygen-local.sh` signs with the on-disk key only. Opt in per
machine with `gpg.ssh.program` in `~/.gitconfig.local`.
