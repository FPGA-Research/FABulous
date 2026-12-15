#!/usr/bin/env python3
"""Convert a binary file to hex format for memory initialization.

This is free and unencumbered software released into the public domain.

Anyone is free to copy, modify, publish, use, compile, sell, or distribute this
software, either in source code form or as a compiled binary, for any purpose,
commercial or non-commercial, and by any means.
"""

from pathlib import Path
from sys import argv

binfile = argv[1]
nbytes = int(argv[2])
outfile = argv[3]

with Path(binfile).open("rb") as f:
    bindata = f.read()

if len(bindata) > nbytes:
    raise ValueError(f"{binfile} has {len(bindata)} bytes, more than {nbytes}")

with Path(outfile).open("w", encoding="utf-8", newline="\n") as f:
    for i in range(nbytes):
        if i < len(bindata):
            print(f"{bindata[i]:02x}", file=f)
        else:
            print("0", file=f)
