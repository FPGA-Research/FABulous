#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["wavedrom==2.0.3.post3", "loguru>=0.7.3"]
# ///
"""Render a WaveJSON timing diagram to an SVG to preview it without a docs build.

Usage: `uv run scripts/render_wavedrom.py <wavejson> <output.svg>`. The Sphinx
build renders `docs/` WaveJSON through `sphinxcontrib.wavedrom` on its own.
"""

import sys
from pathlib import Path

import wavedrom
from loguru import logger


def main(argv: list[str]) -> None:
    """Render a WaveJSON source to an SVG.

    Parameters
    ----------
    argv : list[str]
        The WaveJSON source path followed by the SVG output path.

    Raises
    ------
    SystemExit
        If the two paths are not both given.
    """
    if len(argv) != 2:
        raise SystemExit(f"usage: {Path(__file__).name} <wavejson> <output.svg>")

    source, target = Path(argv[0]), Path(argv[1])
    target.write_text(wavedrom.render(source.read_text()).tostring() + "\n")
    logger.info(f"{source} -> {target}")


if __name__ == "__main__":
    main(sys.argv[1:])
