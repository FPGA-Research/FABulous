# bash needs no PATH fix-up: nix develop sources ~/.bashrc before this hook.
if [ -n "${FAB_NIX_SHELL:-}" ]; then
  case "${FAB_NIX_SHELL}" in
    fish)
      export _FAB_NIX_BIN_PATH="@nixBinPath@"
      exec fish -C "source @fishInit@"
      ;;
    tcsh|csh)
      export _FAB_NIX_BIN_PATH="@nixBinPath@"
      export _FAB_REAL_HOME="$HOME"
      HOME="@tcshHome@" exec tcsh
      ;;
    bash) ;;
    *) exec "${FAB_NIX_SHELL}" ;;
  esac
fi
