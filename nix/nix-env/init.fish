for p in (string split ":" "$_FAB_NIX_BIN_PATH")
  test -n "$p"; and fish_add_path --global --prepend --move $p
end
set -e _FAB_NIX_BIN_PATH
