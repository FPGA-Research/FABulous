# Consumable FABulous package: the project's console-script entrypoints
# (FABulous, fabulous) wrapped so the EDA toolchain is on PATH and the runtime
# environment is preset. This is the non-editable counterpart to the dev shell.
{
  lib,
  pkgs,
  virtualenv,
  toolchain,
}:
let
  # Entry point of the AppImage: runs the given command inside the toolchain
  # environment, or opens an interactive shell when there is none.
  bashrc = pkgs.writeText "fabulous-bashrc" ''
    PS1='\[\033[1;32m\][FABulous:\w]\$\[\033[0m\] '
    # Without the user's bashrc, bash would truncate ~/.bash_history to 500 entries.
    unset HISTFILE
  '';
  shell = pkgs.writeShellScript "fabulous-shell" ''
    # The AppImage launcher uses this to test that the bundled store works.
    if [ "$1" = --probe ]; then
      exit 0
    fi
    if [ $# -gt 0 ]; then
      exec -- "$@"
    fi
    exec ${pkgs.bashInteractive}/bin/bash --rcfile ${bashrc} -i
  '';
in
pkgs.runCommand "fabulous"
  {
    nativeBuildInputs = [ pkgs.makeWrapper ];
    meta = {
      description = "FABulous FPGA fabric generator (wrapped with its EDA toolchain)";
      mainProgram = "FABulous";
    };
  }
  ''
    mkdir -p $out/bin
    # librelane is wrapped too so downstream chip projects get a ready-to-run
    # front-end CLI (with the FABulous plugin discovered and the EDA tools on
    # PATH) without re-deriving the environment themselves.
    wrapArgs=(
      --prefix PATH : ${lib.makeBinPath toolchain.toolPackages}
      --prefix PYTHONPATH : "${toolchain.tkinter-python-path}"
      --set PYTHONWARNINGS "${toolchain.envVars.PYTHONWARNINGS}"
    )
    for prog in FABulous fabulous librelane; do
      # tkinter is missing from the uv-built venv's interpreter, so add it from
      # nixpkgs. librelane is intentionally NOT added: it comes from the venv
      # (pinned by uv.lock), so its version is controlled on the Python side
      # rather than forced to the flake input. librelane finds the EDA tools via
      # PATH (shutil.which), so the venv's librelane works with them as-is.
      makeWrapper ${virtualenv}/bin/$prog $out/bin/$prog "''${wrapArgs[@]}"
    done
    # The wrapped programs above, then the rest of the venv (bit_gen, task,
    # python), come before the tools on PATH.
    makeWrapper ${shell} $out/bin/fabulous-shell "''${wrapArgs[@]}" \
      --prefix PATH : "$out/bin:${virtualenv}/bin"
  ''
