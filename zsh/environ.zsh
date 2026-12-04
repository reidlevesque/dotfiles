#! /bin/zsh

export TZ="America/New_York"

if [[ $OSTYPE == linux* ]]; then
  export BUILDKITE_NO_KEYRING=1
fi

# Subspace checkout that subspace-crew reads its bridge scripts from.
subspace_home="${SUBSPACE_HOME:-$HOME/dev/gitlab-master/okilani/subspace}"
if [[ -d "${subspace_home}" ]]; then
  export SUBSPACE_HOME="${subspace_home}"
fi
unset subspace_home
