"""Tests for top-level wrapper generation (`gen_top_wrapper`)."""

import re
from pathlib import Path
from typing import TYPE_CHECKING

from fabulous.fabric_definition.bel import Bel
from fabulous.fabric_definition.define import IO
from fabulous.fabric_definition.fabric import Fabric
from fabulous.fabric_generator.code_generator.code_generator_Verilog import (
    VerilogCodeGenerator,
)
from fabulous.fabric_generator.gen_fabric.gen_top_wrapper import generate_top_wrapper
from tests.conftest import make_empty_tile

if TYPE_CHECKING:
    from fabulous.fabric_definition.tile import Tile


def _io_bel() -> Bel:
    """Build a BEL exposing one external output, as an IO tile's BEL does.

    Every row uses the same prefix, so the wrapper vectorises the output into
    one `A_O` port with a bit per row.
    """
    return Bel(
        src=Path("IO.v"),
        prefix="A_",
        module_name="IO_stub",
        internal=[],
        external=[("A_O", IO.OUTPUT)],
        config_port=[],
        shared_port=[],
        config_bit=0,
        bel_map={},
        user_clk=False,
        ports_vectors={},
        carry={},
        local_shared={},
    )


def _io_column(rows: int) -> Fabric:
    """A single column of IO tiles, one external output per row."""
    tiles: list[Tile] = []
    for y in range(rows):
        tile = make_empty_tile(f"IO_Y{y}")
        tile.bels = [_io_bel()]
        tiles.append(tile)
    return Fabric(
        fabric_dir=Path(),
        tile=[[tile] for tile in tiles],
        number_of_rows=rows,
        number_of_columns=1,
        tile_dic={tile.name: tile for tile in tiles},
    )


def test_vector_bit_zero_is_the_south_row(tmp_path: Path) -> None:
    """Bit 0 of a vectorised external port names the south tile, Y0."""
    out = tmp_path / "top.v"
    writer = VerilogCodeGenerator()
    writer.out_file_name = out
    generate_top_wrapper(writer, _io_column(rows=3))
    text = out.read_text()

    bit_of_row = {
        int(bit): int(y)
        for y, bit in re.findall(r"\.Tile_X0Y(\d+)_A_O\(A_O\[(\d+)\]\)", text)
    }
    assert bit_of_row, f"no vectorised external port emitted:\n{text}"
    assert bit_of_row == {0: 0, 1: 1, 2: 2}, text
