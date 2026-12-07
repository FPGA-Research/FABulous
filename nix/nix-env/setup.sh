if [ -n "${VIRTUAL_ENV:-}" ] && type deactivate &>/dev/null; then
  deactivate
fi
unset VIRTUAL_ENV CONDA_PREFIX CONDA_DEFAULT_ENV

export REPO_ROOT=$(git rev-parse --show-toplevel 2>/dev/null || echo "")
. @virtualenv@/bin/activate

_nix_py="@tkinterPythonPath@"
VENV_SITE=$(python -c 'import site; print(site.getsitepackages()[0])' 2>/dev/null || true)
# LIBRELANE_EXTRA_PYTHONPATH is read here, not at eval time, because
# builtins.getEnv is always empty under pure flake evaluation.
_extra="${LIBRELANE_EXTRA_PYTHONPATH:+:$LIBRELANE_EXTRA_PYTHONPATH}"
if [ -n "$VENV_SITE" ]; then
  export PYTHONPATH="$_nix_py:$VENV_SITE:$REPO_ROOT$_extra"
else
  export PYTHONPATH="$_nix_py:$REPO_ROOT$_extra"
fi

@materializePlugin@

export PATH="@nixBinPath@:$PATH"
export PS1="\[\033[1;34m\][fab-nix]\[\033[0m\] ${PS1:-\$ }"
