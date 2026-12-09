"""Connectivity tests for `generate_super_tile` RTL emission.

Every test here elaborates the generated supertile with Yosys (via
`YosysJson`) and checks the _netlist_, not the RTL text. Two terminals are
connected iff they share Yosys net IDs, so a signal that merely appears in the
RTL but is wired to the wrong net (undeclared or truncated) fails.

A supertile wraps a 2D grid of tiles and chains their configuration and clock
signals. The directions:

- _FrameData_ flows West to East: tile `(x, y)` consumes the `FrameData_O`
  of tile `(x-1, y)`; the first column reads a boundary input port and the
  last column drives a boundary output port.
- _FrameStrobe_ flows vertically: tile `(x, y)` consumes the `FrameStrobe_O` of
  the tile to its south, `(x, y-1)`.
- _UserCLK_ chains from the tile on `user_clk_side` (default SOUTH, i.e.
  `(x, y-1)`), so the ladder direction is configurable.

A tile's output is wired to a neighbour when that neighbour exists inside the
grid, otherwise to the matching supertile boundary port. Issue #875 was a
one-index error that wired the inter-column FrameData net to the wrong place;
the connectivity checks below pin the full electrical chain, holes included.

These tests need a real Yosys on `PATH` (the project's Nix toolchain). They
skip cleanly when it is absent.
"""

from collections.abc import Callable
from itertools import pairwise
from pathlib import Path

import pytest

from fabulous.custom_exception import InvalidSupertileDefinition
from fabulous.fabric_definition.bel import Bel
from fabulous.fabric_definition.configmem import empty_config_mem
from fabulous.fabric_definition.define import (
    IO,
    USER_CLK_PREDECESSOR,
    ConfigBitMode,
    Direction,
    Side,
)
from fabulous.fabric_definition.port import TilePort
from fabulous.fabric_definition.supertile import SuperTile
from fabulous.fabric_definition.switch_matrix import SwitchMatrix
from fabulous.fabric_definition.tile import Tile
from fabulous.fabric_generator.code_generator.code_generator_Verilog import (
    VerilogCodeGenerator,
)
from fabulous.fabric_generator.gen_fabric.gen_tile import generate_super_tile
from fabulous.fabric_generator.parser.parse_csv import parse_port_line
from tests.fabric_definition.conftest import make_empty_tile
from tests.fabric_gen_test.conftest import GridConnectivity, Netlist

_ROWS = ["NORTH,N1BEG,0,-1,N1END,4", "SOUTH,S1BEG,0,1,S1END,4", "NORTH,Co,0,-1,Ci,1"]


def _tile_from_rows(name: str, rows: list[str]) -> Tile:
    """Build a tile whose ports come from tile CSV port rows."""
    return make_empty_tile(
        name, [port for row in rows for port in parse_port_line(row)[0]]
    )


def grid(rows: int, cols: int) -> list[list[Tile | None]]:
    """Build a fully-populated `rows` x `cols` tile grid."""
    return [[make_empty_tile(f"T_X{x}Y{y}") for x in range(cols)] for y in range(rows)]


def shape(layout: list[str]) -> list[list[Tile | None]]:
    """Build a tile_map from ASCII art: `#` is a tile, `.` is an empty cell.

    All rows must be the same length (a rectangular bounding box with holes).
    """
    return [
        [
            make_empty_tile(f"T_X{x}Y{y}") if cell == "#" else None
            for x, cell in enumerate(row)
        ]
        for y, row in enumerate(layout)
    ]


# Non-rectangular layouts (bounding box with holes). These exercise boundary
# detection on every interior and exterior edge far more than a full grid.
SHAPES = {
    "I_vertical": ["#", "#", "#"],
    "I_horizontal": ["###"],
    "L": ["#..", "#..", "###"],
    "T": ["###", ".#.", ".#."],
    "C": ["###", "#..", "###"],
    "U": ["#.#", "#.#", "###"],
    "O_ring": ["###", "#.#", "###"],
    "S": [".##", ".#.", "##."],
    "Z": ["##.", ".#.", ".##"],
    "plus": [".#.", "###", ".#."],
    "staircase": ["#..", "##.", ".##"],
}


def _tile_stub(
    tile: Tile,
    config_bit_mode: ConfigBitMode = ConfigBitMode.FRAME_BASED,
) -> str:
    """Emit a body-less module matching `tile`'s wrapper-facing interface.

    Yosys needs each instantiated sub-tile defined so it can resolve the
    hierarchy and assign net IDs to every instance port. The body is empty on
    purpose, since the tests check how the wrapper wires instances together, not
    what a tile does internally. Port set / widths mirror what
    `generate_super_tile` connects (FrameBitsPerRow=32, MaxFramesPerCol=20).
    """
    decls: list[str] = []
    for p in (
        tile.get_north_side_ports()
        + tile.get_east_side_ports()
        + tile.get_west_side_ports()
        + tile.get_south_side_ports()
    ):
        width = (abs(p.x_offset) + abs(p.y_offset)) * p.wire_count - 1
        direction = "input" if p.io_direction == IO.INPUT else "output"
        decls.append(f"    {direction} [{width}:0] {p.name}")
    for bel in tile.bels:
        decls += [f"    input {p.name}" for p in bel.external_input_ports]
        decls += [f"    output {p.name}" for p in bel.external_output_ports]
    decls += [
        "    input  UserCLK",
        "    output UserCLKo",
    ]
    if config_bit_mode == ConfigBitMode.FRAME_BASED:
        decls += [
            "    output [19:0] FrameStrobe_O",
            "    input  [31:0] FrameData",
            "    input  [19:0] FrameStrobe",
            "    output [31:0] FrameData_O",
        ]
    elif config_bit_mode == ConfigBitMode.FLIPFLOP_CHAIN:
        decls += [
            "    input  CONFin",
            "    output CONFout",
            "    input  CONF_CLK",
        ]
    body = ",\n".join(decls)
    return (
        f"\nmodule {tile.name} #(parameter [639:0] Emulate_Bitstream=640'b0) (\n"
        f"{body}\n);\nendmodule\n"
    )


def _bel_stub(bel: Bel) -> str:
    """Emit a body-less module matching a supertile BEL's wrapper-facing pins.

    Only the pins `generate_super_tile` connects are declared, which for a BEL
    with no vector ports is just the shared clock.
    """
    decls = ["    input UserCLK"] if bel.with_user_clk else []
    body = ",\n".join(decls)
    return f"\nmodule {bel.module_name} (\n{body}\n);\nendmodule\n"


def supertile_grid(
    netlist: Netlist, tile_map: list[list[Tile | None]]
) -> GridConnectivity:
    """Wrap an elaborated supertile in the generic `GridConnectivity` facade.

    Supplies the supertile's `Tile_X{x}Y{y}_<name>` instance naming and derives
    cell occupancy from `tile_map`. The `Tile_X#Y#_` coordinate pattern keeps the
    phantom-cell check from matching BEL or boundary ports that lack it.
    """
    occupied = {
        (x, y)
        for y, row in enumerate(tile_map)
        for x in range(len(row))
        if tile_map[y][x] is not None
    }

    def instance_name(x: int, y: int) -> str:
        tile = tile_map[y][x]
        assert tile is not None
        return f"Tile_X{x}Y{y}_{tile.name}"

    return GridConnectivity(
        netlist,
        occupied=occupied,
        instance_name=instance_name,
        coord_pattern=r"Tile_X(\d+)Y(\d+)_",
    )


@pytest.fixture
def supertile_netlist(
    elaborate: Callable[..., Netlist], tmp_path: Path
) -> Callable[..., GridConnectivity]:
    """Render a supertile (plus stub sub-tiles) and elaborate it with Yosys."""

    def _build(
        tile_map: list[list[Tile | None]],
        bels: list[Bel] | None = None,
        master_coords: tuple[int, int] | None = None,
        *,
        disable_user_clk: bool = False,
        config_bit_mode: ConfigBitMode = ConfigBitMode.FRAME_BASED,
        user_clk_side: Side = Side.SOUTH,
    ) -> GridConnectivity:
        tiles = [t for row in tile_map for t in row if t is not None]
        st = SuperTile(
            name="ST",
            tile_dir=Path(),
            tiles=tiles,
            tile_map=tile_map,
            bels=bels or [],
            master_tile_coords=master_coords,
            config_mem=empty_config_mem(Path("ConfigMem.csv")),
        )
        out = tmp_path / "ST.v"
        writer = VerilogCodeGenerator()
        writer.out_file_name = out
        generate_super_tile(
            writer,
            st,
            disable_user_clk=disable_user_clk,
            config_bit_mode=config_bit_mode,
            user_clk_side=user_clk_side,
        )
        text = out.read_text()
        for tile in {t.name: t for t in tiles}.values():
            text += _tile_stub(tile, config_bit_mode=config_bit_mode)
        for bel in {b.module_name: b for b in bels or []}.values():
            text += _bel_stub(bel)
        return supertile_grid(elaborate(text, name="ST"), tile_map)

    return _build


# (1, 1) is the degenerate single-tile supertile: a normal tile is exactly this
# case, so the config/clock chain must wire every terminal straight to a boundary
# port (no neighbours, no internal nets). See TestSingleTile for the explicit
# equivalence contract.
GRIDS = [(1, 1), (1, 2), (2, 2), (5, 2), (3, 3)]


class TestConfigChainConnectivity:
    """Each tile's config/clock terminals tie to the correct neighbour or port."""

    def _check(
        self,
        net: GridConnectivity,
        tile_map: list[list[Tile | None]],
        user_clk_side: Side = Side.SOUTH,
    ) -> None:
        dx, dy = USER_CLK_PREDECESSOR[user_clk_side]
        for y in range(len(tile_map)):
            for x in range(len(tile_map[y])):
                if not net.exists(x, y):
                    continue

                # FrameData flows West->East.
                fd_in = net.cell_net(x, y, "FrameData")
                if net.exists(x - 1, y):
                    assert fd_in == net.cell_net(x - 1, y, "FrameData_O")
                else:
                    assert fd_in == net.top_port_net(f"Tile_X{x}Y{y}_FrameData")

                fd_out = net.cell_net(x, y, "FrameData_O")
                if net.exists(x + 1, y):
                    assert fd_out == net.cell_net(x + 1, y, "FrameData")
                else:
                    assert fd_out == net.top_port_net(f"Tile_X{x}Y{y}_FrameData_O")

                # FrameStrobe climbs from the south edge (producer at y-1).
                south, north = y - 1, y + 1
                fs_in = net.cell_net(x, y, "FrameStrobe")
                if net.exists(x, south):
                    assert fs_in == net.cell_net(x, south, "FrameStrobe_O")
                else:
                    assert fs_in == net.top_port_net(f"Tile_X{x}Y{y}_FrameStrobe")

                fs_out = net.cell_net(x, y, "FrameStrobe_O")
                if net.exists(x, north):
                    assert fs_out == net.cell_net(x, north, "FrameStrobe")
                else:
                    assert fs_out == net.top_port_net(f"Tile_X{x}Y{y}_FrameStrobe_O")

                # UserCLK is buffered from the predecessor on user_clk_side.
                clk_in = net.cell_net(x, y, "UserCLK")
                if net.exists(x + dx, y + dy):
                    assert clk_in == net.cell_net(x + dx, y + dy, "UserCLKo")
                else:
                    assert clk_in == net.top_port_net(f"Tile_X{x}Y{y}_UserCLK")

                clk_out = net.cell_net(x, y, "UserCLKo")
                if net.exists(x - dx, y - dy):
                    assert clk_out == net.cell_net(x - dx, y - dy, "UserCLK")
                else:
                    assert clk_out == net.top_port_net(f"Tile_X{x}Y{y}_UserCLKo")

    @pytest.mark.parametrize(("rows", "cols"), GRIDS)
    def test_rectangular_grids(
        self,
        supertile_netlist: Callable[..., GridConnectivity],
        rows: int,
        cols: int,
    ) -> None:
        tile_map = grid(rows, cols)
        self._check(supertile_netlist(tile_map), tile_map)

    @pytest.mark.parametrize("name", sorted(SHAPES))
    def test_irregular_shapes(
        self, supertile_netlist: Callable[..., GridConnectivity], name: str
    ) -> None:
        tile_map = shape(SHAPES[name])
        self._check(supertile_netlist(tile_map), tile_map)

    @pytest.mark.parametrize("side", sorted(USER_CLK_PREDECESSOR))
    @pytest.mark.parametrize("name", sorted(SHAPES))
    def test_user_clk_side(
        self,
        supertile_netlist: Callable[..., GridConnectivity],
        name: str,
        side: Side,
    ) -> None:
        tile_map = shape(SHAPES[name])
        net = supertile_netlist(tile_map, user_clk_side=side)
        self._check(net, tile_map, side)


class TestCrossBoundaryDriverSinks:
    """The library's driver/sink API confirms cross-tile nets, bit by bit."""

    def test_cross_column_framedata_net(
        self, supertile_netlist: Callable[..., GridConnectivity]
    ) -> None:
        # The column-0 -> column-1 FrameData net is the exact path issue #875
        # broke. Check every bit: the bug truncated the 32-bit bus to a 1-bit
        # implicit net, so the upper bits resolved to constants, not the driver.
        net = supertile_netlist(grid(1, 2))
        fd_out = net.cell_net(0, 0, "FrameData_O")
        assert len(fd_out) == 32

        for bit in fd_out:
            assert net.driver(bit) == ("Tile_X0Y0_T_X0Y0", "FrameData_O")
            assert ("Tile_X1Y0_T_X1Y0", "FrameData") in net.sinks(bit)

    def test_cross_row_framestrobe_net(
        self, supertile_netlist: Callable[..., GridConnectivity]
    ) -> None:
        """The strobe climbs from the south row to the north one."""
        net = supertile_netlist(grid(2, 1))
        fs_out = net.cell_net(0, 0, "FrameStrobe_O")
        assert len(fs_out) == 20

        for bit in fs_out:
            assert net.driver(bit) == ("Tile_X0Y0_T_X0Y0", "FrameStrobe_O")
            assert ("Tile_X0Y1_T_X0Y1", "FrameStrobe") in net.sinks(bit)


class TestNoPhantomCells:
    """Holes must never leak a phantom tile into the generated interface."""

    @pytest.mark.parametrize("name", sorted(SHAPES))
    def test_only_occupied_cells_are_referenced(
        self, supertile_netlist: Callable[..., GridConnectivity], name: str
    ) -> None:
        tile_map = shape(SHAPES[name])
        net = supertile_netlist(tile_map)

        # Exact equality: every occupied cell is named, and no hole leaks in.
        assert net.referenced_cells() == net.occupied


class TestClockMode:
    """`disable_user_clk` drops the clock network from the interface."""

    def test_disable_user_clk_removes_clock_ports(
        self, supertile_netlist: Callable[..., GridConnectivity]
    ) -> None:
        net = supertile_netlist(grid(2, 2), disable_user_clk=True)
        assert not any("UserCLK" in p for p in net.top_port_names())
        # The config chain is unaffected: column 0 still feeds column 1.
        assert net.cell_net(0, 0, "FrameData_O") == net.cell_net(1, 0, "FrameData")


class TestConfigBitMode:
    """`FLIPFLOP_CHAIN` has no frame-based configuration interface
    and `FRAME_BASED` has no flipflop chain configuration interface.
    """

    def test_flipflop_chain_has_no_frame_ports(
        self, supertile_netlist: Callable[..., GridConnectivity]
    ) -> None:
        net = supertile_netlist(
            grid(1, 2), config_bit_mode=ConfigBitMode.FLIPFLOP_CHAIN
        )
        assert not any("FrameData" in p for p in net.top_port_names())
        assert not any("FrameStrobe" in p for p in net.top_port_names())

    def test_frame_based_has_no_flipflop_chain_ports(
        self, supertile_netlist: Callable[..., GridConnectivity]
    ) -> None:
        net = supertile_netlist(grid(1, 2), config_bit_mode=ConfigBitMode.FRAME_BASED)
        assert not any("CONF" in p for p in net.top_port_names())


class TestFlipFlopChainConfClkBraodcast:
    """In FlopFlopChain mode, CONF_CLK is one global net, not a chain.

    Every tile's `CONF_CLK` input must resolve to the same net as the top-level
    `CONF_CLK` boundary port.
    """

    @pytest.mark.parametrize(("rows", "cols"), GRIDS)
    def test_conf_clk_is_broadcast_to_every_tile(
        self,
        supertile_netlist: Callable[..., GridConnectivity],
        rows: int,
        cols: int,
    ) -> None:
        tile_map = grid(rows, cols)
        net = supertile_netlist(tile_map, config_bit_mode=ConfigBitMode.FLIPFLOP_CHAIN)

        top_conf_clk = net.top_port_net("CONF_CLK")

        for y in range(rows):
            for x in range(cols):
                assert net.cell_net(x, y, "CONF_CLK") == top_conf_clk

    @pytest.mark.parametrize("name", sorted(SHAPES))
    def test_conf_clk_broadcast_irregular_shapes(
        self,
        supertile_netlist: Callable[..., GridConnectivity],
        name: str,
    ) -> None:
        tile_map = shape(SHAPES[name])
        net = supertile_netlist(tile_map, config_bit_mode=ConfigBitMode.FLIPFLOP_CHAIN)

        top_conf_clk = net.top_port_net("CONF_CLK")

        for y, row in enumerate(tile_map):
            for x, t in enumerate(row):
                if t is None:
                    continue
                assert net.cell_net(x, y, "CONF_CLK") == top_conf_clk


class TestFlipFlopChainSingleTile:
    """A 1x1 FF-mode supertile is a transparent wrapper around one tile."""

    def test_conf_in_reaches_tile_and_conf_out_reaches_boundary(
        self, supertile_netlist: Callable[..., GridConnectivity]
    ) -> None:
        net = supertile_netlist(
            grid(1, 1), config_bit_mode=ConfigBitMode.FLIPFLOP_CHAIN
        )
        assert net.cell_net(0, 0, "CONFin") == net.top_port_net("CONFin")
        assert net.cell_net(0, 0, "CONFout") == net.top_port_net("CONFout")


class TestFlipFlopChainConnectivity:
    """In FlipFlopChain mode, CONFin/CONFout form one row-major chain.

    The top-level `CONFin` feeds the first occupied tile in row-major order;
    each tile's `CONFout` feeds the next occupied tile's `CONFin`; the last
    tile's `CONFout` drives the top-level `CONFout`. Holes are skipped, but
    the chain continues across them.
    """

    @staticmethod
    def _chain_order(tile_map: list[list[Tile | None]]) -> list[tuple[int, int]]:
        """Occupied cells in the same row-major order generate_super_tile uses."""
        return [
            (x, y)
            for y, row in enumerate(tile_map)
            for x, tile in enumerate(row)
            if tile is not None
        ]

    def _check(self, net: GridConnectivity, tile_map: list[list[Tile | None]]) -> None:
        chain = self._chain_order(tile_map)
        assert chain, "test grid must have at least one occupied cell"

        first_x, first_y = chain[0]
        last_x, last_y = chain[-1]

        # Boundary -> first tile.
        assert net.cell_net(first_x, first_y, "CONFin") == net.top_port_net("CONFin")

        # Tile -> tile, in row-major order.
        for (px, py), (cx, cy) in pairwise(chain):
            assert net.cell_net(px, py, "CONFout") == net.cell_net(cx, cy, "CONFin")

        # Last tile -> boundary.
        assert net.cell_net(last_x, last_y, "CONFout") == net.top_port_net("CONFout")

    @pytest.mark.parametrize(("rows", "cols"), GRIDS)
    def test_rectangular_grids(
        self,
        supertile_netlist: Callable[..., GridConnectivity],
        rows: int,
        cols: int,
    ) -> None:
        tile_map = grid(rows, cols)
        net = supertile_netlist(tile_map, config_bit_mode=ConfigBitMode.FLIPFLOP_CHAIN)
        self._check(net, tile_map)

    @pytest.mark.parametrize("name", sorted(SHAPES))
    def test_irregular_shapes(
        self,
        supertile_netlist: Callable[..., GridConnectivity],
        name: str,
    ) -> None:
        tile_map = shape(SHAPES[name])
        net = supertile_netlist(tile_map, config_bit_mode=ConfigBitMode.FLIPFLOP_CHAIN)
        self._check(net, tile_map)


class TestSupertileBelClock:
    """A supertile BEL shares the master tile's clock net."""

    def _clock_bel(self) -> Bel:
        return Bel(
            src=Path("ClkBel.v"),
            prefix="",
            module_name="ClkBel",
            internal=[],
            external=[],
            config_port=[],
            shared_port=[],
            config_bit=0,
            bel_map={},
            user_clk=True,
            ports_vectors={},
            carry={},
            local_shared={},
        )

    @pytest.mark.parametrize("master_row", [0, 1])
    def test_bel_clock_matches_the_master_tile(
        self,
        supertile_netlist: Callable[..., GridConnectivity],
        master_row: int,
    ) -> None:
        """The BEL takes the same clock net the master tile itself takes.

        The master tile's source is its south neighbour's `UserCLKo`, or its own
        boundary `UserCLK` when it sits on the south edge. Picking the north
        neighbour instead would hand the BEL a clock one hop further down the
        chain.
        """
        tile_map = grid(2, 1)
        net = supertile_netlist(
            tile_map, bels=[self._clock_bel()], master_coords=(0, master_row)
        )

        bel_clk = net.netlist.cell_net("Inst_ST_ClkBel", "UserCLK")
        assert bel_clk == net.cell_net(0, master_row, "UserCLK")

        south = master_row - 1
        if net.exists(0, south):
            assert bel_clk == net.cell_net(0, south, "UserCLKo")
        else:
            assert bel_clk == net.top_port_net(f"Tile_X0Y{master_row}_UserCLK")


class TestBelExternalPorts:
    """BEL external IO is wired straight through to the supertile boundary."""

    def test_external_bel_ports_connect_to_boundary(
        self, supertile_netlist: Callable[..., GridConnectivity]
    ) -> None:
        bel = Bel(
            src=Path("MyBel.v"),
            prefix="",
            module_name="MyBel",
            internal=[],
            external=[("io_in", IO.INPUT), ("io_out", IO.OUTPUT)],
            config_port=[],
            shared_port=[],
            config_bit=0,
            bel_map={},
            user_clk=False,
            ports_vectors={},
            carry={},
            local_shared={},
        )
        tile = Tile(
            name="BelTile",
            ports=[],
            bels=[bel],
            tile_dir=Path(),
            switch_matrix=SwitchMatrix(matrix_file=Path(), connections={}),
            config_mem=empty_config_mem(Path("ConfigMem.csv")),
            gen_ios=[],
            user_clk=False,
        )
        net = supertile_netlist([[tile]])

        assert net.top_port_net("io_in") == net.cell_net(0, 0, "io_in")
        assert net.cell_net(0, 0, "io_out") == net.top_port_net("io_out")


class TestInterTileRouting:
    """Routing outputs on an inner edge reach the neighbouring tile's input."""

    def test_inner_edge_output_reaches_neighbour(
        self, supertile_netlist: Callable[..., GridConnectivity]
    ) -> None:
        # Left tile drives a 2-wide East-going bus out of its east side; the
        # right tile reads it in on its west side.
        left = Tile(
            name="Left",
            ports=[
                TilePort(
                    name="E_out",
                    io_direction=IO.OUTPUT,
                    width=2,
                    side_of_tile=Side.EAST,
                    wire_direction=Direction.EAST,
                    source_name="E_out",
                    x_offset=1,
                    y_offset=0,
                    destination_name="E_in",
                    wire_count=2,
                )
            ],
            bels=[],
            tile_dir=Path(),
            switch_matrix=SwitchMatrix(matrix_file=Path(), connections={}),
            config_mem=empty_config_mem(Path("ConfigMem.csv")),
            gen_ios=[],
            user_clk=False,
        )
        right = Tile(
            name="Right",
            ports=[
                TilePort(
                    name="E_in",
                    io_direction=IO.INPUT,
                    width=2,
                    side_of_tile=Side.WEST,
                    wire_direction=Direction.EAST,
                    source_name="E_out",
                    x_offset=1,
                    y_offset=0,
                    destination_name="E_in",
                    wire_count=2,
                )
            ],
            bels=[],
            tile_dir=Path(),
            switch_matrix=SwitchMatrix(matrix_file=Path(), connections={}),
            config_mem=empty_config_mem(Path("ConfigMem.csv")),
            gen_ios=[],
            user_clk=False,
        )
        net = supertile_netlist([[left, right]])

        e_out = net.cell_net(0, 0, "E_out")
        assert len(e_out) == 2
        assert e_out == net.cell_net(1, 0, "E_in")

    @pytest.mark.parametrize("bottom_rows", [_ROWS, list(reversed(_ROWS))])
    def test_inner_edge_wired_by_channel_regardless_of_csv_row_order(
        self,
        supertile_netlist: Callable[..., GridConnectivity],
        bottom_rows: list[str],
    ) -> None:
        """Subtiles whose CSVs list the shared channels in another order."""
        top, bottom = _tile_from_rows("Top", _ROWS), _tile_from_rows("Bot", bottom_rows)
        net = supertile_netlist([[bottom], [top]])

        assert net.cell_net(0, 0, "N1BEG") == net.cell_net(0, 1, "N1END")
        assert net.cell_net(0, 0, "Co") == net.cell_net(0, 1, "Ci")
        assert net.cell_net(0, 1, "S1BEG") == net.cell_net(0, 0, "S1END")

    def test_inner_edge_channel_named_at_one_end_per_subtile(
        self, supertile_netlist: Callable[..., GridConnectivity]
    ) -> None:
        """Each subtile names only its own end, as the DSP subtiles do."""
        top = _tile_from_rows("Top", ["NORTH,NULL,0,-1,bot2top,2"])
        bottom = _tile_from_rows("Bot", ["NORTH,bot2top,0,-1,NULL,2"])
        net = supertile_netlist([[bottom], [top]])

        assert net.cell_net(0, 0, "bot2top") == net.cell_net(0, 1, "bot2top")

    def test_inner_edge_input_without_matching_output_raises(
        self, tmp_path: Path
    ) -> None:
        """An input whose channel the neighbouring subtile does not drive."""
        top = _tile_from_rows("Top", _ROWS)
        bottom = _tile_from_rows("Bot", _ROWS[:2])
        st = SuperTile(
            name="ST",
            tile_dir=Path(),
            tiles=[top, bottom],
            tile_map=[[bottom], [top]],
            config_mem=empty_config_mem(Path("ConfigMem.csv")),
        )
        writer = VerilogCodeGenerator()
        writer.out_file_name = tmp_path / "ST.v"

        with pytest.raises(InvalidSupertileDefinition, match="Ci"):
            generate_super_tile(writer, st)


class TestSingleTile:
    """A single-tile supertile is a transparent wrapper around one tile.

    This pins the invariant the planned `Tile`/`SuperTile` unification relies on:
    a normal tile is a 1x1 supertile. With no neighbours, every config/clock
    terminal must surface straight to a same-named boundary port, the wrapper
    must declare no internal cross-tile nets, and the single occupant is the only
    referenced cell.
    """

    # (terminal port, boundary suffix, expected bit width); UserCLK* are scalar.
    CONFIG_CLOCK_PORTS = [
        ("FrameData", "FrameData", 32),
        ("FrameData_O", "FrameData_O", 32),
        ("FrameStrobe", "FrameStrobe", 20),
        ("FrameStrobe_O", "FrameStrobe_O", 20),
        ("UserCLK", "UserCLK", 1),
        ("UserCLKo", "UserCLKo", 1),
    ]

    def test_every_terminal_reaches_boundary(
        self, supertile_netlist: Callable[..., GridConnectivity]
    ) -> None:
        net = supertile_netlist(grid(1, 1))

        for port, suffix, width in self.CONFIG_CLOCK_PORTS:
            cell = net.cell_net(0, 0, port)
            assert len(cell) == width
            assert cell == net.top_port_net(f"Tile_X0Y0_{suffix}")

    def test_no_internal_nets_or_phantom_cells(
        self, supertile_netlist: Callable[..., GridConnectivity]
    ) -> None:
        net = supertile_netlist(grid(1, 1))
        assert net.referenced_cells() == {(0, 0)}
