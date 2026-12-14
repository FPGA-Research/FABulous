# The release AppImage: nix build --impure --file nix/appimage.nix
let
  system = builtins.currentSystem;
  arch = builtins.head (builtins.split "-" system);
  fabulous = builtins.getFlake "git+file://${toString ../.}?shallow=1";
  # Do not bump past this commit until
  # https://github.com/ralismark/nix-appimage/pull/31 is merged: later versions
  # fail to start on hosts without Nix.
  nix-appimage = builtins.getFlake "github:ralismark/nix-appimage/7946addbc0d97e358a6d7aefe5e82310f0fe6b18";
  pkgs = fabulous.inputs.nixpkgs.legacyPackages.${system};

  # The project's static binaries, because nixpkgs' pkgsStatic.proot does not
  # build. 5.3.0 is the last release with one for aarch64.
  proot = pkgs.fetchurl (
    {
      x86_64-linux = {
        url = "https://github.com/proot-me/proot/releases/download/v5.5.0/proot";
        hash = "sha256-2xhTAKnaq7zoasp2MtjH/cQkn28VMXGVQBO3DF9JHsA=";
      };
      aarch64-linux = {
        url = "https://github.com/proot-me/proot/releases/download/v5.3.0/proot-v5.3.0-aarch64-static";
        hash = "sha256-+hCxp4GML1sdy1g0RQVww2jJ7PZtMVIVCWIblcRTikU=";
      };
    }
    .${system}
  );

  apprun = pkgs.runCommand "AppRun" { } ''
    mkdir -p $out/mountroot
    cp ${nix-appimage.packages.${system}.appimage-appruns.userns-chroot}/AppRun $out/userns-chroot
    install -m 755 ${proot} $out/proot
    install -m 755 ${./appimage-run.sh} $out/AppRun
  '';
in
(nix-appimage.lib.${system}.mkAppImage.override { mkappimage-apprun = apprun; }) {
  program = "${fabulous.packages.${system}.default}/bin/fabulous-shell";
  pname = "FABulous-${arch}";
  # With the gzip default the file is too big for a GitHub release asset.
  squashfsArgs = [
    "-comp zstd"
    "-Xcompression-level 19"
    "-b 1M"
  ];
}
