"""Tests for fabric, tile, switch-matrix, BEL, and wire geometry generation."""

import csv
from pathlib import Path

import pytest

from fabulous.custom_exception import InvalidPortTypeError
from fabulous.fabric_definition.bel import Bel
from fabulous.fabric_definition.configmem import empty_config_mem
from fabulous.fabric_definition.define import IO, Direction, Side
from fabulous.fabric_definition.fabric import Fabric
from fabulous.fabric_definition.port import TilePort
from fabulous.fabric_definition.supertile import SuperTile
from fabulous.fabric_definition.switch_matrix import SwitchMatrix
from fabulous.fabric_definition.tile import Tile
from fabulous.geometry_generator.bel_geometry import BelGeometry
from fabulous.geometry_generator.fabric_geometry import GENERATOR_VERSION
from fabulous.geometry_generator.geometry_gen import GeometryGenerator
from fabulous.geometry_generator.geometry_obj import Border, Location, opposite_io
from fabulous.geometry_generator.port_geometry import PortGeometry, PortType
from fabulous.geometry_generator.sm_geometry import SmGeometry
from fabulous.geometry_generator.tile_geometry import TileGeometry
from fabulous.geometry_generator.wire_geometry import (
    StairWires,
    WireConstraints,
    WireGeometry,
)


def _make_port(
    name: str,
    io_direction: IO,
    side: Side,
    wire_direction: Direction,
    source: str,
    dest: str,
    *,
    x_offset: int = 0,
    y_offset: int = 0,
    wire_count: int = 2,
) -> TilePort:
    return TilePort(
        name=name,
        io_direction=io_direction,
        width=wire_count,
        side_of_tile=side,
        wire_direction=wire_direction,
        source_name=source,
        x_offset=x_offset,
        y_offset=y_offset,
        destination_name=dest,
        wire_count=wire_count,
    )


def _make_tile(
    name: str,
    tmp_path: Path,
    ports: list[TilePort] | None = None,
    bels: list[Bel] | None = None,
) -> Tile:
    tile_dir = tmp_path / name
    return Tile(
        name=name,
        ports=ports or [],
        bels=bels or [],
        tile_dir=tile_dir / f"{name}.csv",
        switch_matrix=SwitchMatrix(
            matrix_file=tile_dir / f"{name}.list",
            connections={},
        ),
        config_mem=empty_config_mem(Path("ConfigMem.csv")),
        gen_ios=[],
        user_clk=False,
        pin_order_config={},
    )


def _make_bel(
    *,
    prefix: str = "LA_",
    module_name: str = "LUT",
    internal: list[tuple[str, IO]] | None = None,
    external: list[tuple[str, IO]] | None = None,
) -> Bel:
    return Bel(
        src=Path(f"{module_name}.v"),
        prefix=prefix,
        module_name=module_name,
        internal=(
            internal
            if internal is not None
            else [("LA_I0", IO.INPUT), ("LA_O", IO.OUTPUT)]
        ),
        external=(
            external
            if external is not None
            else [("LA_EXT_IN", IO.INPUT), ("LA_EXT_OUT", IO.OUTPUT)]
        ),
        config_port=[],
        shared_port=[],
        config_bit=0,
        bel_map={},
        user_clk=False,
        ports_vectors={},
        carry={},
        local_shared={},
    )


def _make_fabric(grid: list[list[Tile | None]], tmp_path: Path) -> Fabric:
    tile_dic: dict[str, Tile] = {}
    for row in grid:
        for tile in row:
            if tile is not None:
                tile_dic.setdefault(tile.name, tile)
    return Fabric(
        fabric_dir=tmp_path,
        tile=grid,
        number_of_rows=len(grid),
        number_of_columns=len(grid[0]) if grid else 0,
        tile_dic=tile_dic,
    )


def _make_full_4x4_fabric(tmp_path: Path) -> Fabric:
    """Build a 4x4 fabric with core, edge termination, and corner tiles."""
    core_ports = [
        _make_port(
            "N1BEG",
            IO.OUTPUT,
            Side.NORTH,
            Direction.NORTH,
            "N1BEG",
            "N1END",
            y_offset=-1,
        ),
        _make_port(
            "N1END",
            IO.INPUT,
            Side.SOUTH,
            Direction.NORTH,
            "N1BEG",
            "N1END",
            y_offset=-1,
        ),
        _make_port(
            "S1BEG",
            IO.OUTPUT,
            Side.SOUTH,
            Direction.SOUTH,
            "S1BEG",
            "S1END",
            y_offset=1,
        ),
        _make_port(
            "S1END", IO.INPUT, Side.NORTH, Direction.SOUTH, "S1BEG", "S1END", y_offset=1
        ),
        _make_port(
            "E1BEG", IO.OUTPUT, Side.EAST, Direction.EAST, "E1BEG", "E1END", x_offset=1
        ),
        _make_port(
            "E1END", IO.INPUT, Side.WEST, Direction.EAST, "E1BEG", "E1END", x_offset=1
        ),
        _make_port(
            "W1BEG", IO.OUTPUT, Side.WEST, Direction.WEST, "W1BEG", "W1END", x_offset=-1
        ),
        _make_port(
            "W1END", IO.INPUT, Side.EAST, Direction.WEST, "W1BEG", "W1END", x_offset=-1
        ),
        _make_port(
            "N2BEG",
            IO.OUTPUT,
            Side.NORTH,
            Direction.NORTH,
            "N2BEG",
            "N2END",
            y_offset=-2,
        ),
        _make_port(
            "N2END",
            IO.INPUT,
            Side.SOUTH,
            Direction.NORTH,
            "N2BEG",
            "N2END",
            y_offset=-2,
        ),
        _make_port(
            "S2BEG",
            IO.OUTPUT,
            Side.SOUTH,
            Direction.SOUTH,
            "S2BEG",
            "S2END",
            y_offset=2,
        ),
        _make_port(
            "S2END", IO.INPUT, Side.NORTH, Direction.SOUTH, "S2BEG", "S2END", y_offset=2
        ),
        _make_port(
            "E2BEG", IO.OUTPUT, Side.EAST, Direction.EAST, "E2BEG", "E2END", x_offset=2
        ),
        _make_port(
            "E2END", IO.INPUT, Side.WEST, Direction.EAST, "E2BEG", "E2END", x_offset=2
        ),
        _make_port(
            "W2BEG", IO.OUTPUT, Side.WEST, Direction.WEST, "W2BEG", "W2END", x_offset=-2
        ),
        _make_port(
            "W2END", IO.INPUT, Side.EAST, Direction.WEST, "W2BEG", "W2END", x_offset=-2
        ),
        _make_port("J_BEG", IO.OUTPUT, Side.ANY, Direction.JUMP, "J_BEG", "J_END"),
        _make_port("J_END", IO.INPUT, Side.ANY, Direction.JUMP, "J_BEG", "J_END"),
        _make_port(
            "J_SOLO",
            IO.OUTPUT,
            Side.ANY,
            Direction.JUMP,
            "J_SOLO",
            "J_NONE",
            wire_count=1,
        ),
    ]
    n_ports = [
        _make_port(
            "S1BEG", IO.OUTPUT, Side.SOUTH, Direction.SOUTH, "S1BEG", "NULL", y_offset=1
        ),
        _make_port(
            "N1END", IO.INPUT, Side.SOUTH, Direction.NORTH, "NULL", "N1END", y_offset=-1
        ),
        _make_port(
            "S2BEG", IO.OUTPUT, Side.SOUTH, Direction.SOUTH, "S2BEG", "NULL", y_offset=2
        ),
        _make_port(
            "N2END", IO.INPUT, Side.SOUTH, Direction.NORTH, "NULL", "N2END", y_offset=-2
        ),
    ]
    s_ports = [
        _make_port(
            "N1BEG",
            IO.OUTPUT,
            Side.NORTH,
            Direction.NORTH,
            "N1BEG",
            "NULL",
            y_offset=-1,
        ),
        _make_port(
            "S1END", IO.INPUT, Side.NORTH, Direction.SOUTH, "NULL", "S1END", y_offset=1
        ),
        _make_port(
            "N2BEG",
            IO.OUTPUT,
            Side.NORTH,
            Direction.NORTH,
            "N2BEG",
            "NULL",
            y_offset=-2,
        ),
        _make_port(
            "S2END", IO.INPUT, Side.NORTH, Direction.SOUTH, "NULL", "S2END", y_offset=2
        ),
    ]
    w_ports = [
        _make_port(
            "E1BEG", IO.OUTPUT, Side.EAST, Direction.EAST, "E1BEG", "NULL", x_offset=1
        ),
        _make_port(
            "W1END", IO.INPUT, Side.EAST, Direction.WEST, "NULL", "W1END", x_offset=-1
        ),
        _make_port(
            "E2BEG", IO.OUTPUT, Side.EAST, Direction.EAST, "E2BEG", "NULL", x_offset=2
        ),
        _make_port(
            "W2END", IO.INPUT, Side.EAST, Direction.WEST, "NULL", "W2END", x_offset=-2
        ),
    ]
    e_ports = [
        _make_port(
            "W1BEG", IO.OUTPUT, Side.WEST, Direction.WEST, "W1BEG", "NULL", x_offset=-1
        ),
        _make_port(
            "E1END", IO.INPUT, Side.WEST, Direction.EAST, "NULL", "E1END", x_offset=1
        ),
        _make_port(
            "W2BEG", IO.OUTPUT, Side.WEST, Direction.WEST, "W2BEG", "NULL", x_offset=-2
        ),
        _make_port(
            "E2END", IO.INPUT, Side.WEST, Direction.EAST, "NULL", "E2END", x_offset=2
        ),
    ]

    nw = _make_tile("NW", tmp_path)
    ne = _make_tile("NE", tmp_path)
    sw = _make_tile("SW", tmp_path)
    se = _make_tile("SE", tmp_path)
    core = _make_tile("CLB", tmp_path, ports=core_ports, bels=[_make_bel()])
    n_term = _make_tile("N_TERM", tmp_path, ports=n_ports)
    s_term = _make_tile("S_TERM", tmp_path, ports=s_ports)
    w_term = _make_tile("W_TERM", tmp_path, ports=w_ports)
    e_term = _make_tile("E_TERM", tmp_path, ports=e_ports)

    grid: list[list[Tile | None]] = [
        [nw, n_term, n_term, ne],
        [w_term, core, core, e_term],
        [w_term, core, core, e_term],
        [sw, s_term, s_term, se],
    ]
    return _make_fabric(grid, tmp_path)


def _assert_orthogonal_and_in_bounds(
    wire: WireGeometry, width: int, height: int
) -> None:
    assert len(wire.path) >= 2
    for point in wire.path:
        assert 0 <= point.x <= width, f"{wire.name}: x={point.x} out of [0, {width}]"
        assert 0 <= point.y <= height, f"{wire.name}: y={point.y} out of [0, {height}]"
    for start, end in zip(wire.path, wire.path[1:], strict=False):
        assert start.x == end.x or start.y == end.y, (
            f"{wire.name}: diagonal segment {start} -> {end}"
        )


def _parse_geometry_sections(csv_path: Path) -> list[tuple[str, list[list[str]]]]:
    """Split a generated geometry CSV into `(section_header, rows)` blocks."""
    sections: list[tuple[str, list[list[str]]]] = []
    current_header: str | None = None
    current_rows: list[list[str]] = []

    with csv_path.open(encoding="utf-8", newline="") as handle:
        for row in csv.reader(handle):
            if not row:
                if current_header is not None:
                    sections.append((current_header, current_rows))
                    current_header = None
                    current_rows = []
                continue
            if current_header is None:
                current_header = row[0]
            else:
                current_rows.append(row)

    if current_header is not None:
        sections.append((current_header, current_rows))
    return sections


def test_location_repr() -> None:
    assert repr(Location(12, 34)) == "12/34"


@pytest.mark.parametrize(
    ("io_dir", "expected"),
    [
        (IO.INPUT, IO.OUTPUT),
        (IO.OUTPUT, IO.INPUT),
        (IO.INOUT, IO.INOUT),
        (IO.NULL, IO.NULL),
    ],
)
def test_opposite_io(io_dir: IO, expected: IO) -> None:
    assert opposite_io(io_dir) == expected


def test_bel_geometry_places_internal_and_external_ports() -> None:
    bel = _make_bel(
        prefix="LA_",
        internal=[("LA_I0", IO.INPUT), ("LA_I1", IO.INPUT), ("LA_O", IO.OUTPUT)],
        external=[("LA_PAD_I", IO.INPUT), ("LA_PAD_O", IO.OUTPUT)],
    )
    bel_geom = BelGeometry()
    padding = 8
    bel_geom.generate_geometry(bel, padding=padding)

    assert bel_geom.name == bel.name
    assert bel_geom.height == 3 + padding
    assert len(bel_geom.internal_port_geoms) == 3
    assert len(bel_geom.external_port_geoms) == 2

    for port_geom in bel_geom.internal_port_geoms:
        assert port_geom.type == PortType.BEL
        assert port_geom.rel_x == 0
        assert 0 <= port_geom.rel_y < bel_geom.height

    for port_geom in bel_geom.external_port_geoms:
        assert port_geom.type == PortType.BEL
        assert port_geom.rel_x == bel_geom.width
        assert 0 <= port_geom.rel_y < bel_geom.height
        assert not port_geom.name.startswith("LA_")

    assert len({p.rel_y for p in bel_geom.internal_port_geoms}) == 3
    assert len({p.rel_y for p in bel_geom.external_port_geoms}) == 2

    bel_geom.adjust_pos(20, 30)
    assert (bel_geom.rel_x, bel_geom.rel_y) == (20, 30)


@pytest.mark.parametrize(
    ("direction", "offset"),
    [
        (Direction.NORTH, -3),
        (Direction.SOUTH, 3),
        (Direction.EAST, 3),
        (Direction.WEST, -3),
    ],
)
def test_stair_wires_and_constraints_match_tile_edges(
    direction: Direction, offset: int
) -> None:
    width, height, group_wires = 100, 100, 2
    stair = StairWires("test_stair")
    stair.generate_geometry(
        ref_x=50,
        ref_y=50,
        offset=offset,
        direction=direction,
        group_wires=group_wires,
        tile_width=width,
        tile_height=height,
    )

    expected_count = group_wires * (abs(offset) - 1)
    assert len(stair.wire_geoms) == expected_count

    for wire in stair.wire_geoms:
        _assert_orthogonal_and_in_bounds(wire, width, height)

    constraints = WireConstraints()
    constraints.add_constraints_of(stair)

    if direction in (Direction.NORTH, Direction.SOUTH):
        assert constraints.north_positions == [w.path[0].x for w in stair.wire_geoms]
        assert constraints.south_positions == [w.path[-1].x for w in stair.wire_geoms]
        assert all(
            w.path[0].y == 0 and w.path[-1].y == height for w in stair.wire_geoms
        )
        assert constraints.east_positions == []
        assert constraints.west_positions == []
    else:
        assert constraints.east_positions == [w.path[0].y for w in stair.wire_geoms]
        assert constraints.west_positions == [w.path[-1].y for w in stair.wire_geoms]
        assert all(w.path[0].x == width and w.path[-1].x == 0 for w in stair.wire_geoms)
        assert constraints.north_positions == []
        assert constraints.south_positions == []


def test_stair_wires_rejects_invalid_direction() -> None:
    stair = StairWires("bad_stair")
    with pytest.raises(InvalidPortTypeError, match="Invalid direction"):
        stair.generate_geometry(
            ref_x=10,
            ref_y=10,
            offset=2,
            direction=Direction.JUMP,
            group_wires=1,
            tile_width=40,
            tile_height=40,
        )


def test_sm_preprocess_ports_sorts_augments_and_merges_jumps() -> None:
    sm_border = SmGeometry()
    sm_border.north_ports = [
        _make_port(
            "N4END",
            IO.INPUT,
            Side.NORTH,
            Direction.NORTH,
            "NULL",
            "N4END",
            y_offset=-4,
            wire_count=2,
        ),
        _make_port(
            "N1END",
            IO.INPUT,
            Side.NORTH,
            Direction.NORTH,
            "NULL",
            "N1END",
            y_offset=-1,
            wire_count=3,
        ),
    ]
    sm_border.east_ports = [
        _make_port(
            "E2BEG",
            IO.OUTPUT,
            Side.EAST,
            Direction.EAST,
            "E2BEG",
            "NULL",
            x_offset=2,
            wire_count=3,
        ),
    ]
    sm_border.jump_ports = [
        _make_port(
            "J_BEG", IO.OUTPUT, Side.ANY, Direction.JUMP, "J_BEG", "J_END", wire_count=2
        ),
        _make_port(
            "J_END", IO.INPUT, Side.ANY, Direction.JUMP, "J_BEG", "J_END", wire_count=2
        ),
        _make_port(
            "J_SOLO",
            IO.OUTPUT,
            Side.ANY,
            Direction.JUMP,
            "J_SOLO",
            "J_MISSING",
            wire_count=1,
        ),
    ]

    # Interior tile keeps multi-tile offsets untouched.
    sm_inner = SmGeometry()
    sm_inner.north_ports = [
        _make_port(
            "N4END",
            IO.INPUT,
            Side.NORTH,
            Direction.NORTH,
            "NULL",
            "N4END",
            y_offset=-4,
            wire_count=2,
        ),
    ]
    sm_inner.preprocess_ports(Border.NONE)
    assert sm_inner.north_ports[0].y_offset == -4
    assert sm_inner.north_ports[0].wire_count == 2

    sm_border.preprocess_ports(Border.CORNER)

    assert [p.name for p in sm_border.north_ports] == ["N1END", "N4END"]
    assert sm_border.north_ports[1].y_offset == 1
    assert sm_border.north_ports[1].wire_count == 8
    assert sm_border.east_ports[0].x_offset == 1
    assert sm_border.east_ports[0].wire_count == 6

    jump_by_name = {p.name: p for p in sm_border.jump_ports}
    assert set(jump_by_name) == {"J_BEG", "J_SOLO"}
    assert jump_by_name["J_BEG"].io_direction == IO.INOUT
    assert jump_by_name["J_SOLO"].io_direction == IO.OUTPUT


def test_sm_generate_bel_ports_mirrors_bel_direction_and_height() -> None:
    bel_geom = BelGeometry()
    bel_geom.generate_geometry(
        _make_bel(internal=[("LA_I0", IO.INPUT), ("LA_O", IO.OUTPUT)]),
        padding=8,
    )
    bel_geom.adjust_pos(rel_x=40, rel_y=12)

    sm = SmGeometry()
    sm.rel_x = 10
    sm.rel_y = 8
    sm.width = 22
    sm.generate_bel_ports([bel_geom])

    assert len(sm.port_geoms) == 2
    for sm_port, bel_port in zip(
        sm.port_geoms, bel_geom.internal_port_geoms, strict=True
    ):
        assert sm_port.name == bel_port.name
        assert sm_port.rel_x == sm.width
        assert sm_port.rel_y == bel_geom.rel_y - sm.rel_y + bel_port.rel_y
        assert sm_port.io_direction == opposite_io(bel_port.io_direction)


def test_fabric_geometry_layout_alignment_and_csv_export(tmp_path: Path) -> None:
    fabric = _make_full_4x4_fabric(tmp_path)
    generator = GeometryGenerator(fabric)
    generator.generate_geometry(padding=8)
    fg = generator.fabric_geometry

    assert fg.tile_geom_map["NW"].border == Border.CORNER
    assert fg.tile_geom_map["NE"].border == Border.CORNER
    assert fg.tile_geom_map["SW"].border == Border.CORNER
    assert fg.tile_geom_map["SE"].border == Border.CORNER
    assert fg.tile_geom_map["N_TERM"].border == Border.NORTHSOUTH
    assert fg.tile_geom_map["S_TERM"].border == Border.NORTHSOUTH
    assert fg.tile_geom_map["W_TERM"].border == Border.EASTWEST
    assert fg.tile_geom_map["E_TERM"].border == Border.EASTWEST
    assert fg.tile_geom_map["CLB"].border == Border.NONE

    # Columns share width, rows share height, and tile_locs tile the fabric.
    tile_grid = [[fg.tile_geom_map[tile.name] for tile in row] for row in fabric.tile]
    for row, tile_row in enumerate(tile_grid):
        for col in range(len(tile_row)):
            assert fg.tile_locs[row][col] == Location(
                sum(tile.width for tile in tile_row[:col]),
                sum(tiles[col].height for tiles in tile_grid[:row]),
            )

    for col in range(fabric.number_of_columns):
        col_widths = {
            fg.tile_geom_map[tile.name].width
            for row in range(fabric.number_of_rows)
            if (tile := fabric.tile[row][col]) is not None
        }
        assert len(col_widths) == 1

    for row in range(fabric.number_of_rows):
        row_heights = {
            fg.tile_geom_map[tile.name].height
            for col in range(fabric.number_of_columns)
            if (tile := fabric.tile[row][col]) is not None
        }
        assert len(row_heights) == 1
        sm_bottoms = {
            fg.tile_geom_map[tile.name].sm_geometry.rel_y
            + fg.tile_geom_map[tile.name].sm_geometry.height
            for col in range(fabric.number_of_columns)
            if (tile := fabric.tile[row][col]) is not None
        }
        assert len(sm_bottoms) == 1

    assert fg.width == sum(
        fg.tile_geom_map[tile.name].width
        for col in range(fabric.number_of_columns)
        if (tile := fabric.tile[0][col]) is not None
    )
    assert fg.height == sum(
        fg.tile_geom_map[tile.name].height
        for row in range(fabric.number_of_rows)
        if (tile := fabric.tile[row][0]) is not None
    )

    # Border termination tiles align their wires with the adjacent interior tile.
    clb = fg.tile_geom_map["CLB"]
    assert sorted(
        fg.tile_geom_map["N_TERM"].wire_constraints.south_positions
    ) == sorted(clb.wire_constraints.north_positions)
    assert sorted(
        fg.tile_geom_map["S_TERM"].wire_constraints.north_positions
    ) == sorted(clb.wire_constraints.south_positions)
    assert sorted(fg.tile_geom_map["W_TERM"].wire_constraints.east_positions) == sorted(
        clb.wire_constraints.west_positions
    )
    assert sorted(fg.tile_geom_map["E_TERM"].wire_constraints.west_positions) == sorted(
        clb.wire_constraints.east_positions
    )

    assert len(clb.stair_wires_list) > 0
    for border_name in ("N_TERM", "S_TERM", "W_TERM", "E_TERM", "NW", "NE", "SW", "SE"):
        assert fg.tile_geom_map[border_name].stair_wires_list == []

    # BEL internal wires run horizontally between the SM right edge and BEL left edge.
    clb_sm = clb.sm_geometry
    for bel_geom in clb.bel_geom_list:
        for bel_port in bel_geom.internal_port_geoms:
            expected_y = bel_port.rel_y + bel_geom.rel_y
            expected_x_pair = {bel_geom.rel_x, clb_sm.rel_x + clb_sm.width}
            assert any(
                len(w.path) == 2
                and {w.path[0].x, w.path[1].x} == expected_x_pair
                and w.path[0].y == expected_y
                and w.path[1].y == expected_y
                for w in clb.wire_geom_list
            )

    for tile_geom in fg.tile_geom_map.values():
        for wire in tile_geom.wire_geom_list:
            _assert_orthogonal_and_in_bounds(wire, tile_geom.width, tile_geom.height)
        for stair in tile_geom.stair_wires_list:
            for wire in stair.wire_geoms:
                _assert_orthogonal_and_in_bounds(
                    wire, tile_geom.width, tile_geom.height
                )

    csv_path = tmp_path / "eFPGA_geometry.csv"
    generator.save_to_csv(csv_path)
    sections = _parse_geometry_sections(csv_path)

    params = dict(sections[0][1])
    assert sections[0][0] == "PARAMS"
    assert params == {
        "GeneratorVersion": GENERATOR_VERSION,
        "Name": fabric.name,
        "Rows": str(fabric.number_of_rows),
        "Columns": str(fabric.number_of_columns),
        "Width": str(fg.width),
        "Height": str(fg.height),
        "Lines": str(fg.total_wire_lines()),
    }

    assert sections[1][0] == "FABRIC_DEF"
    assert sections[1][1] == [
        [tile.name if tile is not None else "Null" for tile in row]
        for row in fabric.tile
    ]
    assert sections[2][0] == "FABRIC_LOCS"
    assert sections[2][1] == [
        [repr(loc) if loc is not None else "Null" for loc in row]
        for row in fg.tile_locs
    ]

    tile_sections = [rows for header, rows in sections if header == "TILE"]
    assert [dict(rows)["Name"] for rows in tile_sections] == sorted(fg.tile_names)
    assert any(
        header == "BEL" and dict(rows)["Name"] == "LUT" for header, rows in sections
    )
    jump_ports = {
        dict(rows)["Name"]: dict(rows)["IO"]
        for header, rows in sections
        if header == "JUMP_PORT"
    }
    assert jump_ports["J_BEG0"] == "INOUT"
    assert jump_ports["J_SOLO0"] == "OUTPUT"

    # Count wire segments emitted per tile section and verify PARAMS["Lines"].
    wire_segments_by_tile: dict[str, int] = {}
    active_tile: str | None = None
    for header, rows in sections:
        if header == "TILE":
            active_tile = dict(rows)["Name"]
            wire_segments_by_tile[active_tile] = 0
        elif header == "WIRE" and active_tile is not None:
            point_count = sum(1 for row in rows if row[0] == "RelX")
            wire_segments_by_tile[active_tile] += point_count - 1

    expected_total_lines = sum(
        wire_segments_by_tile[tile.name]
        for row in fabric.tile
        for tile in row
        if tile is not None
    )
    assert expected_total_lines == fg.total_wire_lines()
    assert expected_total_lines > 0


def test_padding_scales_fabric_dimensions(tmp_path: Path) -> None:
    fabric = _make_full_4x4_fabric(tmp_path)
    small = GeometryGenerator(fabric)
    small.generate_geometry(padding=4)
    large = GeometryGenerator(fabric)
    large.generate_geometry(padding=16)

    assert large.fabric_geometry.width > small.fabric_geometry.width
    assert large.fabric_geometry.height > small.fabric_geometry.height


def test_sparse_fabric_handles_null_cells(tmp_path: Path) -> None:
    n_term = _make_tile(
        "N_TERM",
        tmp_path,
        ports=[
            _make_port(
                "S1BEG",
                IO.OUTPUT,
                Side.SOUTH,
                Direction.SOUTH,
                "S1BEG",
                "NULL",
                y_offset=1,
            )
        ],
    )
    core = _make_tile(
        "CLB",
        tmp_path,
        ports=[
            _make_port(
                "N1BEG",
                IO.OUTPUT,
                Side.NORTH,
                Direction.NORTH,
                "N1BEG",
                "NULL",
                y_offset=-1,
            )
        ],
    )
    grid: list[list[Tile | None]] = [
        [None, n_term, None],
        [None, core, None],
    ]
    fabric = _make_fabric(grid, tmp_path)
    generator = GeometryGenerator(fabric)
    generator.generate_geometry(padding=8)
    fg = generator.fabric_geometry

    assert fg.tile_geom_map["N_TERM"].border == Border.CORNER
    assert fg.tile_geom_map["CLB"].border == Border.CORNER
    assert fg.tile_locs[0][0] is None
    assert fg.tile_locs[0][2] is None
    assert fg.tile_locs[0][1] is not None
    assert fg.tile_locs[1][1] is not None
    assert "Null" in repr(fg)

    csv_path = tmp_path / "sparse.csv"
    generator.save_to_csv(csv_path)
    sections = _parse_geometry_sections(csv_path)
    assert sections[1][1] == [["Null", "N_TERM", "Null"], ["Null", "CLB", "Null"]]
    assert sections[2][1][0][0] == "Null"
    assert sections[2][1][0][2] == "Null"


def test_supertile_bel_is_placed_in_master_tile(tmp_path: Path) -> None:
    top_tile = _make_tile("ST_TOP", tmp_path)
    bot_tile = _make_tile("ST_BOT", tmp_path)
    top_tile.part_of_super_tile = True
    bot_tile.part_of_super_tile = True
    super_bel = _make_bel(
        prefix="SUPER_",
        module_name="DSP",
        internal=[("SUPER_A", IO.INPUT), ("SUPER_Y", IO.OUTPUT)],
        external=[],
    )
    super_tile = SuperTile(
        name="DSP_SUPER",
        tile_dir=tmp_path / "DSP_SUPER.csv",
        tiles=[top_tile, bot_tile],
        tile_map=[[top_tile], [bot_tile]],
        config_mem=empty_config_mem(Path("ConfigMem.csv")),
        bels=[super_bel],
    )
    fabric = Fabric(
        fabric_dir=tmp_path,
        tile=[[top_tile], [bot_tile]],
        number_of_rows=2,
        number_of_columns=1,
        tile_dic={"ST_TOP": top_tile, "ST_BOT": bot_tile},
        super_tile_dic={"DSP_SUPER": super_tile},
    )

    generator = GeometryGenerator(fabric)
    generator.generate_geometry(padding=8)
    fg = generator.fabric_geometry

    mx, my = super_tile.get_master_tile_coords()
    master_name = super_tile.tile_at(mx, my).name
    other_name = "ST_BOT" if master_name == "ST_TOP" else "ST_TOP"
    assert [b.name for b in fg.tile_geom_map[master_name].bel_geom_list] == [
        super_bel.name
    ]
    assert fg.tile_geom_map[other_name].bel_geom_list == []


def test_direct_wires_raise_when_neighbour_has_too_few_positions() -> None:
    tile_geom = TileGeometry(
        name="N_TERM", width=80, height=80, border=Border.NORTHSOUTH
    )
    tile_geom.sm_geometry.rel_x = 20
    tile_geom.sm_geometry.rel_y = 8
    tile_geom.sm_geometry.width = 24
    tile_geom.sm_geometry.height = 24
    tile_geom.sm_geometry.port_geoms = [
        PortGeometry(
            "S0",
            "S0",
            "S0",
            PortType.SWITCH_MATRIX,
            IO.OUTPUT,
            0,
            8,
            Side.SOUTH,
            1,
            Direction.SOUTH,
        ),
        PortGeometry(
            "S1",
            "S1",
            "S1",
            PortType.SWITCH_MATRIX,
            IO.OUTPUT,
            0,
            9,
            Side.SOUTH,
            1,
            Direction.SOUTH,
        ),
    ]
    constraints = WireConstraints()
    constraints.north_positions = [12]
    tile_geom.neighbour_constraints = constraints
    tile_geom.neighbour_name = "CLB"

    with pytest.raises(ValueError, match="more SOUTH direct wires"):
        tile_geom.generate_direct_wires(padding=8)


def test_direct_wires_raise_when_side_is_undefined() -> None:
    tile_geom = TileGeometry(name="BAD", width=80, height=80)
    tile_geom.sm_geometry.port_geoms = [
        PortGeometry(
            "P0",
            "P0",
            "P0",
            PortType.SWITCH_MATRIX,
            IO.OUTPUT,
            0,
            0,
            Side.ANY,
            1,
            Direction.NORTH,
        ),
    ]
    with pytest.raises(InvalidPortTypeError, match="offset 1 and no tile side"):
        tile_geom.generate_direct_wires(padding=8)


def test_indirect_wires_raise_when_side_is_undefined() -> None:
    tile_geom = TileGeometry(name="BAD", width=80, height=80)
    tile_geom.sm_geometry.port_geoms = [
        PortGeometry(
            "P0",
            "P0",
            "P0",
            PortType.SWITCH_MATRIX,
            IO.OUTPUT,
            0,
            0,
            Side.ANY,
            2,
            Direction.NORTH,
        ),
    ]
    with pytest.raises(
        InvalidPortTypeError, match="abs\\(offset\\) > 1 and no tile side"
    ):
        tile_geom.generate_indirect_wires()


def test_fabric_geometry_rejects_supertile_in_tile_grid(tmp_path: Path) -> None:
    sub_tile = _make_tile("SUB", tmp_path)
    sub_tile.part_of_super_tile = True
    super_tile = SuperTile(
        name="SUPER",
        tile_dir=tmp_path / "SUPER.csv",
        tiles=[sub_tile],
        tile_map=[[sub_tile]],
        config_mem=empty_config_mem(Path("ConfigMem.csv")),
    )
    fabric = Fabric(
        fabric_dir=tmp_path,
        tile=[[sub_tile]],
        number_of_rows=1,
        number_of_columns=1,
        tile_dic={"SUB": sub_tile},
        super_tile_dic={"SUPER": super_tile},
    )
    # Force a supertile name into the tile grid after validation.
    sub_tile.name = "SUPER"
    with pytest.raises(TypeError, match="is a supertile, not a tile"):
        GeometryGenerator(fabric).generate_geometry()
