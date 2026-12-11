#!/bin/sh
# First program the AppImage starts. Nix binaries only run from /nix/store, so
# make the bundled store appear there.
here=$(dirname "$(readlink -f "$0")")

# User namespaces run at full speed, but Ubuntu 24.04+ blocks them by default.
# The probe runs `true` in the bundled shell, so it covers every launch step.
if "$here/userns-chroot" true 2>/dev/null; then
    exec "$here/userns-chroot" "$@"
fi

echo "FABulous: user namespaces are not available, using proot instead (slower)." >&2
exec "$here/proot" -b "$here/nix:/nix" "$(readlink "$here/entrypoint")" "$@"
