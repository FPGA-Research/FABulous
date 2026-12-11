# GHDL built from source for aarch64 Linux, where no binary release exists.
# The LLVM backend, because the mcode one can only generate x86 code.
{
  ghdl-llvm,
  # nixpkgs' default GNAT does not support aarch64 Linux.
  gnat15,
  stdenv,
  lib,
}:
(ghdl-llvm.override { gnat = gnat15; }).overrideAttrs (old: {
  # Ship the Ada runtime and use the normal libgcc: referring to GNAT's would
  # pull the whole compiler into the runtime closure.
  postFixup = old.postFixup + ''
    rm $out/lib/libghdl.a $out/lib/libghdl.link
    install -m 755 -t $out/lib ${gnat15.cc}/lib/gcc/*/*/adalib/libgnat-15.so
    for file in $out/bin/ghdl1-llvm $out/lib/libghdl-*.so $out/lib/libgnat-15.so; do
      rpath=$(patchelf --print-rpath "$file" \
        | sed "s|${gnat15.cc}/[^:]*/adalib|$out/lib|; s|${lib.getLib gnat15.cc}|${lib.getLib stdenv.cc.cc}|")
      patchelf --set-rpath "$rpath" "$file"
    done
  '';
  outputChecks.out.disallowedRequisites = [ gnat15.cc ];
})
