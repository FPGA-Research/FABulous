if [ "${FAB_NIX_NO_CHECK:-}" = "1" ]; then
  return 0 2>/dev/null || exit 0
fi

TOOLS="yosys:yosys nextpnr-generic:nextpnr openroad:openroad"
MISSING=""
for entry in $TOOLS; do
  cmd="${entry%%:*}"
  label="${entry##*:}"
  path=$(which "$cmd" 2>/dev/null)
  if [ -z "$path" ] || ! echo "$path" | grep -q "^/nix/"; then
    MISSING="$MISSING $label"
  fi
done

if [ -n "$MISSING" ]; then
  echo >&2 "ERROR: The following EDA tools are not from the Nix store:$MISSING"
  echo >&2 "Please report this issue at https://github.com/FPGA-Research/FABulous/issues"
  return 1 2>/dev/null || exit 1
fi
