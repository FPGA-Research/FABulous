"""Tests for parsing tile port lines from CSV fabric definitions."""

import re
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest

from fabulous.custom_exception import (
    InvalidFabricDefinition,
    InvalidFabricParameter,
    InvalidPortType,
    InvalidSwitchMatrixDefinition,
    InvalidTileDefinition,
)
from fabulous.fabric_definition.define import IO, ConfigBitMode, Direction, Origin, Side
from fabulous.fabric_definition.fabric import Fabric
from fabulous.fabric_definition.tile import Tile
from fabulous.fabric_generator.parser.parse_csv import (
    parse_port_line,
    parse_tile_from_dir,
    parseFabricCSV,
    parseSupertilesCSV,
    parseTilesCSV,
)
from fabulous.fabulous_settings import init_context
from tests.conftest import make_empty_tile

# (kind, OUTPUT/start side, INPUT/end side, unit x_offset, unit y_offset) with a
# canonical bottom-left unit offset for the direction (north is +y, east is +x).
DIRECTIONAL_CASES = [
    ("NORTH", Side.NORTH, Side.SOUTH, 0, 1),
    ("SOUTH", Side.SOUTH, Side.NORTH, 0, -1),
    ("EAST", Side.EAST, Side.WEST, 1, 0),
    ("WEST", Side.WEST, Side.EAST, -1, 0),
]

# Every case again per origin, with the y offset negated for the top-left one.
ORIGIN_OFFSET_CASES = [
    (origin, kind, x_off, y_off * origin.north_step)
    for origin in Origin
    for kind, _, _, x_off, y_off in DIRECTIONAL_CASES
]


class TestDirectionalPorts:
    """NORTH/SOUTH/EAST/WEST lines produce an OUTPUT/INPUT port pair."""

    @pytest.mark.parametrize(
        ("kind", "startSide", "endSide", "x_off", "y_off"), DIRECTIONAL_CASES
    )
    def test_two_ports_with_expected_io_and_sides(
        self, kind: str, startSide: Side, endSide: Side, x_off: int, y_off: int
    ) -> None:
        ports, common_wire_pair = parse_port_line(
            f"{kind},N1BEG,{x_off},{y_off},N1END,4"
        )

        assert len(ports) == 2
        output, input_ = ports

        assert output.io_direction is IO.OUTPUT
        assert output.name == "N1BEG"
        assert output.side_of_tile is startSide

        assert input_.io_direction is IO.INPUT
        assert input_.name == "N1END"
        assert input_.side_of_tile is endSide

        assert common_wire_pair == ("N1BEG", "N1END")

    @pytest.mark.parametrize(("origin", "kind", "x_off", "y_off"), ORIGIN_OFFSET_CASES)
    def test_shared_attributes_carry_through(
        self, origin: Origin, kind: str, x_off: int, y_off: int
    ) -> None:
        ports, _ = parse_port_line(
            f"{kind},N2BEG,{x_off * 2},{y_off * 2},N2END,8", origin=origin
        )

        for port in ports:
            assert port.wire_direction is Direction[kind]
            assert port.source_name == "N2BEG"
            assert port.destination_name == "N2END"
            assert port.x_offset == x_off * 2
            assert port.y_offset == y_off * 2
            assert port.wire_count == 8

    @pytest.mark.parametrize(("origin", "kind", "x_off", "y_off"), ORIGIN_OFFSET_CASES)
    def test_authored_offset_sign_is_ignored(
        self, origin: Origin, kind: str, x_off: int, y_off: int
    ) -> None:
        """The direction token, not the authored sign, fixes the offset.

        A fabric may write either sign for a NORTH or SOUTH wire. The sign is
        derived from the direction token and the origin, so the authored one is
        ignored and existing projects stay readable under either convention.
        """
        # Feed the sign-flipped offset; expect the canonical one back.
        ports, _ = parse_port_line(
            f"{kind},N1BEG,{-x_off},{-y_off},N1END,4", origin=origin
        )

        for port in ports:
            assert port.x_offset == x_off
            assert port.y_offset == y_off

    @pytest.mark.parametrize(
        "bad_line",
        ["NORTH,N1BEG,1,1,N1END,4", "EAST,E1BEG,1,1,E1END,4"],
    )
    def test_diagonal_cardinal_wire_rejected(self, bad_line: str) -> None:
        """A cardinal wire with a non-zero orthogonal offset is rejected."""
        with pytest.raises(InvalidSwitchMatrixDefinition):
            parse_port_line(bad_line)

    def test_null_destination_keeps_name_and_pairs(self) -> None:
        ports, common_wire_pair = parse_port_line("SOUTH,S4BEG,0,4,NULL,4")

        assert ports[1].name == "NULL"
        assert common_wire_pair == ("S4BEG", "NULL")


class TestJumpPorts:
    """JUMP lines stay within a tile, so both ports sit on Side.ANY."""

    def test_two_ports_on_any_side(self) -> None:
        ports, _ = parse_port_line("JUMP,J_SR_BEG,0,0,J_SR_END,1")

        assert len(ports) == 2
        output, input_ = ports

        assert output.io_direction is IO.OUTPUT
        assert output.name == "J_SR_BEG"
        assert input_.io_direction is IO.INPUT
        assert input_.name == "J_SR_END"

        assert all(p.wire_direction is Direction.JUMP for p in ports)
        assert all(p.side_of_tile is Side.ANY for p in ports)

    def test_no_common_wire_pair(self) -> None:
        _, common_wire_pair = parse_port_line("JUMP,J_SR_BEG,0,0,J_SR_END,1")

        assert common_wire_pair is None


class TestUnknownPortType:
    """Lines that are not a known wire direction are rejected."""

    @pytest.mark.parametrize("kind", ["BEL", "MATRIX", "north", "FOO"])
    def test_raises_invalid_port_type(self, kind: str) -> None:
        with pytest.raises(InvalidPortType, match="Unknown port type"):
            parse_port_line(f"{kind},SRC_BEG,0,0,DST_END,1")


class TestPortNameTrailingDigit:
    """A declared port name must not end in a digit.

    Trailing digits are reserved for the index that wire expansion appends
    (``N1BEG`` -> `N1BEG0`, `N1BEG1` ...). A declared name that already
    ends in a digit (e.g. ``X0_Y4_2_X0_Y3``) becomes ambiguous once the index
    is appended, because downstream the trailing digits are read back as a bit
    index. Reject such names at the parsing boundary.
    """

    @pytest.mark.parametrize("kind", ["NORTH", "SOUTH", "EAST", "WEST", "JUMP"])
    def test_source_name_ending_in_digit_raises(self, kind: str) -> None:
        line = f"{kind},X0_Y4_2_X0_Y3,0,0,DST_END,1"
        with pytest.raises(InvalidPortType, match="digit"):
            parse_port_line(line)

    @pytest.mark.parametrize("kind", ["NORTH", "SOUTH", "EAST", "WEST", "JUMP"])
    def test_destination_name_ending_in_digit_raises(self, kind: str) -> None:
        line = f"{kind},SRC_BEG,0,0,X0_Y4_2_X0_Y3,1"
        with pytest.raises(InvalidPortType, match="digit"):
            parse_port_line(line)

    def test_single_trailing_digit_raises(self) -> None:
        with pytest.raises(InvalidPortType, match="digit"):
            parse_port_line("JUMP,BUS3,0,0,J_END,1")

    @pytest.mark.parametrize(
        "line",
        [
            "JUMP,J_SR_BEG,0,0,J_SR_END,1",
            "NORTH,N1BEG,0,-1,N1END,4",
            "SOUTH,S4BEG,0,4,NULL,4",
            "NORTH,NULL,0,-1,N1END,4",
        ],
    )
    def test_valid_names_do_not_raise(self, line: str) -> None:
        ports, _ = parse_port_line(line)
        assert ports


class TestUserCLKDirection:
    """`UserCLKDirection` in the Parameters block sets `Fabric.userCLKSide`."""

    @staticmethod
    def _set_direction(project: Path, value: str) -> Path:
        csv = project / "fabric.csv"
        csv.write_text(
            csv.read_text().replace(
                "ParametersBegin,", f"ParametersBegin,\nUserCLKDirection,{value},", 1
            )
        )
        return csv

    @pytest.mark.parametrize(
        ("value", "side"),
        [
            ("S2N", Side.SOUTH),
            ("N2S", Side.NORTH),
            ("W2E", Side.WEST),
            ("E2W", Side.EAST),
        ],
    )
    def test_direction_maps_to_entry_side(
        self, project: Path, value: str, side: Side
    ) -> None:
        init_context(project)
        fabric = parseFabricCSV(str(self._set_direction(project, value)))
        assert fabric.userCLKSide is side

    def test_default_is_south(self, project: Path) -> None:
        init_context(project)
        assert parseFabricCSV(str(project / "fabric.csv")).userCLKSide is Side.SOUTH

    def test_invalid_direction_raises(self, project: Path) -> None:
        init_context(project)
        with pytest.raises(InvalidFabricParameter, match="UP"):
            parseFabricCSV(str(self._set_direction(project, "UP")))


EMPTY_PREFIX_CUSTOM_PRIM_FIELDS = [
    pytest.param(",ADD_AS_CUSTOM_PRIM", "", id="empty_prefix"),
    pytest.param("ADD_AS_CUSTOM_PRIM", "", id="keyword_in_prefix_field"),
]


@pytest.mark.parametrize(("fields", "prefix"), EMPTY_PREFIX_CUSTOM_PRIM_FIELDS)
def test_tile_bel_add_as_custom_prim(project: Path, fields: str, prefix: str) -> None:
    """A tile BEL flagged `ADD_AS_CUSTOM_PRIM` lands in `custom_prims.v`."""
    init_context(project)
    prims = project / "user_design" / "custom_prims.v"
    prims.unlink(missing_ok=True)
    csv = project / "Tile" / "DSP" / "DSP_bot" / "DSP_bot.csv"
    csv.write_text(
        csv.read_text().replace("BEL,./MULADD.v,", f"BEL,./MULADD.v,{fields},", 1)
    )

    (tile,), _ = parseTilesCSV(csv)

    assert [bel.prefix for bel in tile.bels if bel.module_name == "MULADD"] == [prefix]
    assert "module MULADD" in prims.read_text()


@pytest.mark.parametrize(
    ("fields", "prefix"),
    [
        *EMPTY_PREFIX_CUSTOM_PRIM_FIELDS,
        pytest.param("MUL_,ADD_AS_CUSTOM_PRIM", "MUL_", id="prefix"),
    ],
)
def test_supertile_bel_add_as_custom_prim(
    project: Path, fields: str, prefix: str
) -> None:
    """A supertile BEL flagged `ADD_AS_CUSTOM_PRIM` lands in `custom_prims.v`."""
    init_context(project)
    prims = project / "user_design" / "custom_prims.v"
    prims.unlink(missing_ok=True)
    csv = project / "Tile" / "DSP" / "ST.csv"
    csv.write_text(f"SuperTILE,ST\nT\nBEL,./DSP_bot/MULADD.v,{fields}\nEndSuperTILE\n")

    (supertile,) = parseSupertilesCSV(csv, {"T": make_empty_tile("T")})

    assert supertile.bels[0].prefix == prefix
    assert "module MULADD" in prims.read_text()


@pytest.mark.parametrize(
    ("old", "new", "copies", "match"),
    [
        pytest.param(
            ",DSP_top,",
            ",LUT4AB,",
            {},
            "Supertile DSP is only partly placed",
            id="partly-placed-supertile",
        ),
        pytest.param(
            "Tile,./Tile/LUT4AB/LUT4AB.csv,",
            "Tile,./Tile/LUT4AB/LUT4AB.csv,\nTile,./Tile/COPY/LUT4AB.csv,",
            {"Tile/COPY": "Tile/LUT4AB"},
            "Tile LUT4AB is defined in both",
            id="duplicate-tile",
        ),
        pytest.param(
            "Supertile,./Tile/DSP/DSP.csv,",
            "Supertile,./Tile/DSP/DSP.csv,\nSupertile,./Tile/DSP/DSP_copy.csv,",
            {"Tile/DSP/DSP_copy.csv": "Tile/DSP/DSP.csv"},
            "Supertile DSP is defined in both",
            id="duplicate-supertile",
        ),
        pytest.param(
            "Tile,./Tile/LUT4AB/LUT4AB.csv,",
            "Tile,./Tile/LUT4AB/LUT4AB.csv,\nTile,./Tile/include/Base.csv,",
            {},
            "defines no TILE",
            id="tile-csv-without-tile",
        ),
    ],
)
def test_invalid_fabric_raises(
    project: Path, old: str, new: str, copies: dict[str, str], match: str
) -> None:
    """A fabric CSV with conflicting or empty tile definitions raises."""
    for copy, original in copies.items():
        if (project / original).is_dir():
            shutil.copytree(project / original, project / copy)
        else:
            shutil.copy(project / original, project / copy)
    fabric_csv = project / "fabric.csv"
    text = fabric_csv.read_text()
    assert old in text
    fabric_csv.write_text(text.replace(old, new))

    init_context(project)
    with pytest.raises(InvalidFabricDefinition, match=match):
        parseFabricCSV(fabric_csv)


def test_fully_unused_supertile_is_allowed(project: Path) -> None:
    """A supertile with none of its subtiles placed parses as unused."""
    fabric_csv = project / "fabric.csv"
    fabric_csv.write_text(
        fabric_csv.read_text()
        .replace(",DSP_top,", ",LUT4AB,")
        .replace(",DSP_bot,", ",LUT4AB,")
    )

    init_context(project)
    fabric = parseFabricCSV(fabric_csv)

    assert "DSP" in fabric.unusedSuperTileDic
    assert "DSP" not in fabric.super_tile_dic


class TestConfigMemLocation:
    """Where a parsed tile expects its `ConfigMem.csv` to be."""

    @pytest.mark.parametrize(
        ("row", "expected"),
        [
            pytest.param(None, "LUT4AB_ConfigMem.csv", id="derived"),
            pytest.param(
                "CONFIGMEM,./elsewhere/Mapping.csv",
                "elsewhere/Mapping.csv",
                id="declared",
            ),
        ],
    )
    def test_the_tile_names_its_mapping_file(
        self, project: Path, row: str | None, expected: str
    ) -> None:
        """A CONFIGMEM line wins; without one the mapping sits beside the tile."""
        tile_csv = project / "Tile/LUT4AB/LUT4AB.csv"
        text = tile_csv.read_text()
        if row is None:
            text = "\n".join(
                line for line in text.splitlines() if not line.startswith("CONFIGMEM,")
            )
        else:
            text = "\n".join(
                row if line.startswith("CONFIGMEM,") else line
                for line in text.splitlines()
            )
        tile_csv.write_text(text + "\n")

        init_context(project)
        fabric = parseFabricCSV(str(project / "fabric.csv"))

        source = fabric.tileDic["LUT4AB"].config_mem.source
        assert source is not None
        assert source == (project / "Tile/LUT4AB" / expected).absolute()


@pytest.mark.parametrize(
    ("mode", "maps_bits"),
    [("frame_based", True), ("FlipFlopChain", False)],
    ids=["frame_based", "flip_flop_chain"],
)
def test_only_a_frame_based_fabric_maps_its_configuration_bits(
    project: Path, mode: str, maps_bits: bool
) -> None:
    """A chain fabric's tiles keep an empty memory."""
    fabric_csv = project / "fabric.csv"
    fabric_csv.write_text(
        fabric_csv.read_text().replace(
            "ConfigBitMode,frame_based,", f"ConfigBitMode,{mode},", 1
        )
    )

    init_context(project)
    fabric = parseFabricCSV(str(fabric_csv))

    assert (fabric.tileDic["LUT4AB"].config_mem.config_bits > 0) is maps_bits


def test_a_supertile_declared_in_the_fabric_csv_maps_into_its_own_directory(
    project: Path,
) -> None:
    """A supertile declared in `fabric.csv` expects its mapping beside its children."""
    init_context(project)
    fabric_csv = project / "fabric.csv"
    fabric = parseFabricCSV(str(fabric_csv))
    fabric_csv.write_text(
        fabric_csv.read_text()
        + "\nSuperTILE,DSP_INLINE,\nDSP_top,\nDSP_bot,\nEndSuperTILE,\n"
    )

    (super_tile,) = parseSupertilesCSV(fabric_csv, fabric.tileDic)

    assert super_tile.config_mem.source.parent == project / "Tile" / "DSP"


def test_a_chain_tile_parsed_from_its_directory_ignores_a_stale_mapping(
    project: Path,
) -> None:
    """A chain tile flow ignores a mapping left by a frame-based run."""
    tile_dir = project / "Tile" / "LUT4AB"
    (tile_dir / "LUT4AB_ConfigMem.csv").write_text("this is not a mapping\n")

    init_context(project)
    tile = parse_tile_from_dir(
        tile_dir,
        "LUT4AB",
        False,
        config_bit_mode=ConfigBitMode.FLIPFLOP_CHAIN,
        frame_bits_per_row=32,
        max_frames_per_col=20,
    )

    assert isinstance(tile, Tile)
    assert tile.config_mem.config_bits == 0


@pytest.mark.parametrize(
    ("matrix", "generate", "match"),
    [
        ("MATRIX,GENERATE", False, "generate_switch_matrix_list"),
        ("MATRIX,./LUT4AB_switch_matrix.csv", True, "only a .list"),
    ],
    ids=["generate-keyword", "non-list"],
)
def test_matrix_list_generation_is_explicit(
    project: Path, matrix: str, generate: bool, match: str
) -> None:
    """`MATRIX,GENERATE` is gone, and only a `.list` matrix can be generated."""
    init_context(project)
    csv = project / "Tile" / "LUT4AB" / "LUT4AB.csv"
    csv.write_text(
        csv.read_text().replace("MATRIX,./LUT4AB_switch_matrix.list", matrix, 1)
    )

    with pytest.raises(InvalidTileDefinition, match=match):
        parseTilesCSV(csv, generate_matrix_list=generate)


def test_fabric_tile_generate_entry_is_rejected(project: Path) -> None:
    """A `Tile,<path>,GENERATE` entry points to generate_custom_tile_config."""
    init_context(project)
    fabric_csv = project / "fabric.csv"
    fabric_csv.write_text(
        fabric_csv.read_text().replace(
            "ParametersEnd", "Tile,./Tile/LUT4AB,GENERATE\nParametersEnd", 1
        )
    )

    with pytest.raises(InvalidFabricDefinition, match="generate_custom_tile_config"):
        parseFabricCSV(str(fabric_csv))


class TestSupertileMasterRow:
    """The master names the same child tile under either origin.

    The CSV is authored north-first, so `DSP_bot` is the south row in both
    cases below. An explicit `MASTER` records a row index against the authored
    order, which bottom-left origin then reverses; the implicit rule picks the
    southernmost occupied row, which is the opposite end of `tileMap` under the
    two origins. Both selections land on the same physical child, and both sit
    at local (0, 1), so comparing coordinates across origins would not catch a
    regression here.
    """

    EXPLICIT_CSV = "SuperTILE,DSP\nDSP_top\nDSP_bot,MASTER\nEndSuperTILE\n"
    IMPLICIT_CSV = "SuperTILE,DSP\nDSP_top\nDSP_bot\nEndSuperTILE\n"

    @pytest.mark.parametrize("origin", list(Origin), ids=lambda o: o.value)
    @pytest.mark.parametrize(
        "csv_body", [EXPLICIT_CSV, IMPLICIT_CSV], ids=["explicit", "implicit"]
    )
    def test_master_names_the_south_child(
        self, origin: Origin, csv_body: str, tmp_path: Path
    ) -> None:
        csv_path = tmp_path / "DSP.csv"
        csv_path.write_text(csv_body)
        tile_dic = {
            name: make_empty_tile(name, pin_order_config={})
            for name in ("DSP_top", "DSP_bot")
        }

        (supertile,) = parseSupertilesCSV(csv_path, tile_dic, origin=origin)

        mx, my = supertile.get_master_tile_coords()
        assert supertile.tile_at(mx, my).name == "DSP_bot"


class TestTopLeftOrigin:
    """`TopLeftOrigin` in fabric.csv selects the coordinate origin."""

    TEMPLATE_LINE = re.compile(r"^TopLeftOrigin,.*\n", re.MULTILINE)

    @classmethod
    def _parse_with(cls, project: Path, line: str) -> Fabric:
        init_context(project)
        csv = project / "fabric.csv"
        text, count = cls.TEMPLATE_LINE.subn(line, csv.read_text())
        assert count == 1, "the project template must set TopLeftOrigin"
        csv.write_text(text)
        return parseFabricCSV(csv)

    @pytest.mark.parametrize(
        ("line", "origin"),
        [
            ("TopLeftOrigin,FALSE\n", Origin.BOTTOM_LEFT),
            ("TopLeftOrigin,TRUE\n", Origin.TOP_LEFT),
            ("", Origin.TOP_LEFT),
        ],
        ids=["false", "true", "absent"],
    )
    def test_value_selects_origin(
        self, project: Path, line: str, origin: Origin
    ) -> None:
        assert self._parse_with(project, line).origin is origin

    def test_bottom_left_stores_the_south_row_first(
        self, project_factory: Callable[..., Path]
    ) -> None:
        """The same fabric.csv yields the same rows, stored the other way up."""

        def row_names(fabric: Fabric, y: int) -> list[str | None]:
            return [None if t is None else t.name for t in fabric.tile[y]]

        top_left = self._parse_with(project_factory(name="tl"), "")
        bottom_left = self._parse_with(
            project_factory(name="bl"), "TopLeftOrigin,FALSE\n"
        )

        assert row_names(bottom_left, 0) == row_names(top_left, -1)
        assert row_names(bottom_left, -1) == row_names(top_left, 0)

    def test_invalid_value_raises(self, project: Path) -> None:
        with pytest.raises(InvalidFabricParameter, match="TopLeftOrigin"):
            self._parse_with(project, "TopLeftOrigin,MAYBE\n")
