#!/bin/sh
# First program the AppImage starts. Nix binaries only run from /nix/store, so
# make the bundled store appear there.
here=$(dirname "$(readlink -f "$0")")

# User namespaces run at full speed, but Ubuntu 24.04+ blocks them by default.
# The probe starts the bundled shell, so it covers every launch step.
if error=$("$here/userns-chroot" --probe 2>&1); then
    exec "$here/userns-chroot" "$@"
fi

echo "$error" >&2
echo "FABulous: user namespaces are not available, using proot instead (slower)." >&2
exec "$here/proot" -b "$here/nix:/nix" "$(readlink "$here/entrypoint")" "$@"
