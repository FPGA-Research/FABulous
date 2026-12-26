# FABulous development shells. Same EDA toolchain as the consumable package,
# but backed by an *editable* virtualenv so source edits reflect without a
# rebuild. The bash/fish/zsh variants differ only in the interactive shell they
# drop into; `nix-env` additionally verifies the tools resolve to /nix/store and
# is the shell used by the `fabulous nix-env` command.
{
  lib,
  pkgs,
  toolchain,
  virtualenv,
  pythonInterpreter,
  repoRoot,
}:
let
  inherit (toolchain)
    tkinter-python-path
    envVars
    toolPackages
    ;

  allPackages = [ virtualenv ] ++ toolPackages;
  prompt = ''\[\033[1;32m\][FABulous-nix:\w]\$\[\033[0m\] '';

  # `librelane_plugin_fabulous` is generated at build time. pip/uv build from
  # the checkout, so an editable install writes it straight there; Nix builds in
  # a sandboxed copy of the source that is discarded, leaving nothing for the
  # editable finder ($REPO_ROOT/librelane_plugin_fabulous) to import. Generate
  # it on startup instead. Skipped when $REPO_ROOT is the /nix/store flake
  # source, which is read-only and ships no editable checkout to write into.
  materializePlugin = ''
    if [ -w "$REPO_ROOT" ]; then
      python -c "import sys; sys.path.insert(0, '$REPO_ROOT'); import build_hooks; build_hooks.materialize_librelane_plugin()"
    fi
  '';

  # Common devshell configuration (bash by default).
  baseShellConfig = {
    devshell.packages = allPackages;
    env = [
      {
        # tkinter only. librelane is deliberately absent so the venv's
        # (uv.lock-pinned) librelane is authoritative and overridable, not
        # shadowed by the flake input.
        name = "NIX_PYTHONPATH";
        value = tkinter-python-path;
      }
      {
        name = "PYTHONWARNINGS";
        value = envVars.PYTHONWARNINGS;
      }
      {
        name = "UV_NO_SYNC";
        value = "1";
      }
      {
        name = "UV_PYTHON";
        value = pythonInterpreter;
      }
      {
        name = "UV_PYTHON_DOWNLOADS";
        value = "never";
      }
      {
        name = "PYTHONNOUSERSITE";
        value = "1";
      }
    ];
    devshell.startup.fabulous-setup = {
      text = ''
        # The editable install resolves fabulous/ and the generated
        # side-packages under $REPO_ROOT, so it has to be the developer's
        # checkout. Only when there is none (e.g. `nix develop github:...`)
        # does it fall back to the read-only flake source in /nix/store.
        if [ -z "''${REPO_ROOT:-}" ]; then
          export REPO_ROOT="$(git rev-parse --show-toplevel 2>/dev/null || echo "${toString repoRoot}")"
        fi
        ORIGINAL_PS1="$PS1"

        . ${virtualenv}/bin/activate
        # Restore original PS1 to avoid double prompt decoration
        export PS1="$ORIGINAL_PS1"

        # Ensure the repository root and the virtualenv site-packages are importable
        VENV_SITE=$(python -c 'import site; print(site.getsitepackages()[0])' 2>/dev/null || true)

        # Build PYTHONPATH: NIX_PYTHONPATH (tkinter) + venv + repo root.
        # $LIBRELANE_EXTRA_PYTHONPATH is appended at runtime so out-of-tree
        # librelane_plugin_* trees stay discoverable; an eval-time
        # builtins.getEnv is always empty under the flake's pure evaluation.
        _extra="''${LIBRELANE_EXTRA_PYTHONPATH:+:$LIBRELANE_EXTRA_PYTHONPATH}"
        if [ -n "$VENV_SITE" ]; then
          export PYTHONPATH="$NIX_PYTHONPATH:$VENV_SITE:$REPO_ROOT$_extra"
        else
          export PYTHONPATH="$NIX_PYTHONPATH:$REPO_ROOT$_extra"
        fi

        ${materializePlugin}
      '';
    };
    devshell.interactive.PS1 = {
      text = ''PS1="${prompt}"'';
    };
    motd = "";
  };

  # An interactive variant that execs into `shell` last, after the environment
  # is set up (the "zzz-" key sorts it after every other interactive hook).
  shellVariant =
    shell:
    pkgs.devshell.mkShell (
      baseShellConfig
      // {
        devshell.interactive."zzz-switch-shell".text = "exec ${shell} -l";
      }
    );
in
{
  # Default: bash. Start in fish/zsh: nix develop .#fish / .#zsh
  default = pkgs.devshell.mkShell baseShellConfig;
  fish = shellVariant "fish";
  zsh = shellVariant "zsh";

  # pkgs.mkShell puts the tools in buildInputs, so `nix develop --command` sees them.
  nix-env =
    let
      nixBinPath = lib.makeBinPath allPackages;
      setupScript = pkgs.replaceVars ./nix-env/setup.sh {
        inherit virtualenv nixBinPath materializePlugin;
        tkinterPythonPath = tkinter-python-path;
      };
      shellSwitchScript = pkgs.replaceVars ./nix-env/shell-switch.sh {
        inherit nixBinPath;
        fishInit = "${./nix-env/init.fish}";
        tcshHome = pkgs.writeTextDir ".tcshrc" (builtins.readFile ./nix-env/tcshrc);
      };
    in
    pkgs.mkShell {
      buildInputs = allPackages;
      shellHook = ''
        . ${setupScript}
        . ${./nix-env/verify.sh}
        . ${shellSwitchScript}
      '';
    };
}
