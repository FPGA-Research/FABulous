"""Tests for parsing tile port lines from CSV fabric definitions."""

import shutil
from pathlib import Path

import pytest

from fabulous.custom_exception import (
    InvalidFabricDefinition,
    InvalidFabricParameter,
    InvalidPortType,
    InvalidTileDefinition,
)
from fabulous.fabric_definition.define import IO, ConfigBitMode, Direction, Side
from fabulous.fabric_definition.tile import Tile
from fabulous.fabric_generator.parser.parse_csv import (
    parse_fabric_csv,
    parse_port_line,
    parse_supertiles_csv,
    parse_tile_from_dir,
    parse_tiles_csv,
)
from fabulous.fabulous_settings import init_context
from tests.conftest import make_empty_tile

# (kind, physical side of the OUTPUT/start port, physical side of the INPUT/end port)
DIRECTIONAL_CASES = [
    ("NORTH", Side.NORTH, Side.SOUTH),
    ("SOUTH", Side.SOUTH, Side.NORTH),
    ("EAST", Side.EAST, Side.WEST),
    ("WEST", Side.WEST, Side.EAST),
]


class TestDirectionalPorts:
    """NORTH/SOUTH/EAST/WEST lines produce an OUTPUT/INPUT port pair."""

    @pytest.mark.parametrize(("kind", "start_side", "end_side"), DIRECTIONAL_CASES)
    def test_two_ports_with_expected_io_and_sides(
        self, kind: str, start_side: Side, end_side: Side
    ) -> None:
        ports, common_wire_pair = parse_port_line(f"{kind},N1BEG,0,-1,N1END,4")

        assert len(ports) == 2
        output, input_ = ports

        assert output.io_direction is IO.OUTPUT
        assert output.name == "N1BEG"
        assert output.side_of_tile is start_side

        assert input_.io_direction is IO.INPUT
        assert input_.name == "N1END"
        assert input_.side_of_tile is end_side

        assert common_wire_pair == ("N1BEG", "N1END")

    @pytest.mark.parametrize("kind", [c[0] for c in DIRECTIONAL_CASES])
    def test_shared_attributes_carry_through(self, kind: str) -> None:
        ports, _ = parse_port_line(f"{kind},N2BEG,0,-2,N2END,8")

        for port in ports:
            assert port.wire_direction is Direction[kind]
            assert port.source_name == "N2BEG"
            assert port.destination_name == "N2END"
            assert port.x_offset == 0
            assert port.y_offset == 2
            assert port.wire_count == 8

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
    """`UserCLKDirection` in the Parameters block sets `Fabric.user_clk_side`."""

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
        fabric = parse_fabric_csv(str(self._set_direction(project, value)))
        assert fabric.user_clk_side is side

    def test_default_is_south(self, project: Path) -> None:
        init_context(project)
        assert parse_fabric_csv(str(project / "fabric.csv")).user_clk_side is Side.SOUTH

    def test_invalid_direction_raises(self, project: Path) -> None:
        init_context(project)
        with pytest.raises(InvalidFabricParameter, match="UP"):
            parse_fabric_csv(str(self._set_direction(project, "UP")))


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

    (tile,), _ = parse_tiles_csv(csv)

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

    (supertile,) = parse_supertiles_csv(csv, {"T": make_empty_tile("T")})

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
        parse_fabric_csv(fabric_csv)


def test_fully_unused_supertile_is_allowed(project: Path) -> None:
    """A supertile with none of its subtiles placed parses as unused."""
    fabric_csv = project / "fabric.csv"
    fabric_csv.write_text(
        fabric_csv.read_text()
        .replace(",DSP_top,", ",LUT4AB,")
        .replace(",DSP_bot,", ",LUT4AB,")
    )

    init_context(project)
    fabric = parse_fabric_csv(fabric_csv)

    assert "DSP" in fabric.unused_super_tile_dic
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
        fabric = parse_fabric_csv(str(project / "fabric.csv"))

        source = fabric.tile_dic["LUT4AB"].config_mem.source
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
    fabric = parse_fabric_csv(str(fabric_csv))

    assert (fabric.tile_dic["LUT4AB"].config_mem.config_bits > 0) is maps_bits


def test_a_supertile_in_a_csv_not_named_after_it_maps_beside_its_children(
    project: Path,
) -> None:
    """A supertile CSV named otherwise expects its mapping beside its children."""
    init_context(project)
    fabric = parse_fabric_csv(str(project / "fabric.csv"))
    csv = project / "Tile" / "other.csv"
    csv.write_text("SuperTILE,DSP_OTHER,\nDSP_top,\nDSP_bot,\nEndSuperTILE,\n")

    (super_tile,) = parse_supertiles_csv(csv, fabric.tile_dic)

    assert super_tile.config_mem.source.parent == project / "Tile" / "DSP"


@pytest.mark.parametrize(
    "block",
    [
        "TILE,INLINE\nEndTILE\n",
        "SuperTILE,DSP_INLINE,\nDSP_top,\nDSP_bot,\nEndSuperTILE,\n",
    ],
    ids=["tile", "supertile"],
)
def test_fabric_csv_rejects_a_tile_block(project: Path, block: str) -> None:
    """A TILE or SuperTILE block inside `fabric.csv` is a definition error."""
    init_context(project)
    fabric_csv = project / "fabric.csv"
    fabric_csv.write_text(fabric_csv.read_text() + "\n" + block)

    with pytest.raises(InvalidFabricDefinition, match="TILE or SuperTILE block"):
        parse_fabric_csv(str(fabric_csv))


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
        parse_tiles_csv(csv, generate_matrix_list=generate)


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
        parse_fabric_csv(str(fabric_csv))


class TestSupertileMasterRow:
    """The master names the south child, `DSP_bot`, of a north-first CSV.

    An explicit `MASTER` records a row index against the authored order, which
    the parser then reverses; the implicit rule picks the southernmost row.
    """

    EXPLICIT_CSV = "SuperTILE,DSP\nDSP_top\nDSP_bot,MASTER\nEndSuperTILE\n"
    IMPLICIT_CSV = "SuperTILE,DSP\nDSP_top\nDSP_bot\nEndSuperTILE\n"

    @pytest.mark.parametrize(
        "csv_body", [EXPLICIT_CSV, IMPLICIT_CSV], ids=["explicit", "implicit"]
    )
    def test_master_names_the_south_child(self, csv_body: str, tmp_path: Path) -> None:
        csv_path = tmp_path / "DSP.csv"
        csv_path.write_text(csv_body)
        tile_dic = {
            name: make_empty_tile(name, pin_order_config={})
            for name in ("DSP_top", "DSP_bot")
        }

        (supertile,) = parse_supertiles_csv(csv_path, tile_dic)

        mx, my = supertile.get_master_tile_coords()
        assert supertile.tile_at(mx, my).name == "DSP_bot"


@pytest.mark.parametrize(("y", "name"), [(0, "S_term_single"), (-1, "N_term_single")])
def test_fabric_grid_stores_the_south_row_first(
    project: Path, y: int, name: str
) -> None:
    """fabric.csv lists rows north-first, so its last row becomes y = 0."""
    init_context(project)
    fabric = parse_fabric_csv(project / "fabric.csv")

    tile = fabric.tile[y][1]
    assert tile is not None
    assert tile.name == name
