# Systematic EDA tool dependency management
# Version-controlled builds with easy hash management
{
  pkgs,
  srcs ? { },
}:

let
  # Helper function to build a tool from flake-locked sources
  buildTool =
    toolName:
    let
      pinnedSrc = srcs.${toolName}; # Assume always provided by flake
      baseArgs = {
        prefetchedSrc = pinnedSrc;
      };
    in
    if builtins.match "^[0-9a-f]{40}$" pinnedSrc.rev == null then
      builtins.error (
        "Resolved rev for " + toString toolName + " is not a commit SHA: " + toString pinnedSrc.rev
      )
    else
      pkgs.callPackage (./tools + "/${toolName}.nix") baseArgs;

  # GHDL: pre-built binaries where upstream provides them
  ghdl-bin =
    let
      tarball =
        if pkgs.stdenv.isLinux then
          srcs.ghdl-linux-bin
        else if pkgs.stdenv.isDarwin then
          srcs.ghdl-darwin-bin
        else
          throw "Unsupported platform for GHDL: ${pkgs.stdenv.hostPlatform.system}";
    in
    pkgs.callPackage ./tools/ghdl-bin.nix {
      prefetchedTarball = tarball;
    };
in
{
  ghdl = if pkgs.stdenv.hostPlatform.system == "aarch64-linux" then pkgs.ghdl-llvm else ghdl-bin;

  nextpnr = buildTool "nextpnr";
  fabulator = buildTool "fabulator";
}
