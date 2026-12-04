"""Tests for hardcoded validation checks in Fabric.__post_init__."""

from collections.abc import Callable
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from fabulous.custom_exception import InvalidFabricDefinition
from fabulous.fabric_definition.configmem import empty_config_mem
from fabulous.fabric_definition.define import Origin
from fabulous.fabric_definition.fabric import Fabric, resolve_wire_pair
from fabulous.fabric_definition.supertile import SuperTile
from fabulous.fabric_definition.tile import Tile
from fabulous.fabric_generator.parser.parse_csv import parse_port_line
from tests.conftest import make_fabric_from_grid
from tests.fabric_definition.conftest import make_empty_tile


class TestFabricValidation:
    """Validate hardcoded bitstream and naming constraints."""

    @pytest.mark.parametrize(
        "overrides",
        [
            pytest.param({}, id="defaults"),
            pytest.param({"numberOfRows": 32}, id="rows_at_boundary"),
            pytest.param({"numberOfColumns": 32}, id="columns_at_boundary"),
            pytest.param(
                {"numberOfRows": 32, "numberOfColumns": 32},
                id="both_at_boundary",
            ),
        ],
    )
    def test_valid_configurations(
        self,
        make_fabric: Callable[..., Fabric],
        overrides: dict,
    ) -> None:
        fabric = make_fabric(**overrides)
        for key, value in overrides.items():
            assert getattr(fabric, key) == value

    @pytest.mark.parametrize(
        ("overrides", "error_match"),
        [
            pytest.param(
                {"numberOfRows": 33},
                "numberOfRows must be less than or equal to 32",
                id="rows_exceed_32",
            ),
            pytest.param(
                {"numberOfRows": 64},
                "numberOfRows must be less than or equal to 32",
                id="rows_far_exceed_32",
            ),
            pytest.param(
                {"numberOfColumns": 33},
                "numberOfColumns must be less than or equal to 32",
                id="columns_exceed_32",
            ),
            pytest.param(
                {"numberOfColumns": 64},
                "numberOfColumns must be less than or equal to 32",
                id="columns_far_exceed_32",
            ),
            pytest.param(
                {"frameBitsPerRow": 16},
                "frameBitsPerRow must be 32",
                id="frame_bits_per_row_wrong",
            ),
            pytest.param(
                {"maxFramesPerCol": 19},
                "maxFramesPerCol must be 20",
                id="max_frames_below_20",
            ),
            pytest.param(
                {"maxFramesPerCol": 21},
                "maxFramesPerCol must be 20",
                id="max_frames_above_20",
            ),
            pytest.param(
                {"frame_select_width": 4},
                "frame_select_width must be 5",
                id="frame_select_width_wrong",
            ),
            pytest.param(
                {"row_select_width": 3},
                "row_select_width must be 5",
                id="row_select_width_wrong",
            ),
            pytest.param(
                {"desync_flag": 10},
                "desync_flag must be 20",
                id="desync_flag_wrong",
            ),
        ],
    )
    def test_invalid_configurations(
        self,
        make_fabric: Callable[..., Fabric],
        overrides: dict,
        error_match: str,
    ) -> None:
        with pytest.raises(ValueError, match=error_match):
            make_fabric(**overrides)

    @pytest.mark.parametrize(
        ("num_bels", "should_raise"),
        [
            pytest.param(26, False, id="bels_at_boundary"),
            pytest.param(27, True, id="bels_exceed_26"),
            pytest.param(30, True, id="bels_far_exceed_26"),
        ],
    )
    def test_tile_bel_count(
        self,
        make_fabric: Callable[..., Fabric],
        num_bels: int,
        should_raise: bool,
    ) -> None:
        tile = MagicMock(spec=Tile)
        tile.ports_info = []
        tile.name = "test_tile"
        tile.bels = [MagicMock() for _ in range(num_bels)]
        if should_raise:
            with pytest.raises(ValueError, match="cannot have more than 26 BELs"):
                make_fabric(tileDic={"test_tile": tile})
        else:
            fabric = make_fabric(tileDic={"test_tile": tile})
            assert len(fabric.tileDic["test_tile"].bels) == num_bels


class TestGetSuperTileContaining:
    """Resolve which SuperTile (if any) a tile belongs to."""

    @staticmethod
    def _make_super_tile(name: str, tile_names: list[str]) -> SuperTile:
        tiles = [make_empty_tile(tile_name) for tile_name in tile_names]
        tile_map: list[list[Tile | None]] = [list(tiles)]
        return SuperTile(
            name=name,
            tileDir=Path(),
            tiles=tiles,
            tileMap=tile_map,
            config_mem=empty_config_mem(Path("ConfigMem.csv")),
        )

    def test_returns_supertile_for_member_tile(
        self, make_fabric: Callable[..., Fabric]
    ) -> None:
        super_tile = self._make_super_tile("SUPER_X", ["SUB_A", "SUB_B"])
        fabric = make_fabric(super_tile_dic={"SUPER_X": super_tile})

        assert fabric.get_super_tile_containing("SUB_A") is super_tile
        assert fabric.get_super_tile_containing("SUB_B") is super_tile

    def test_returns_none_for_non_member_tile(
        self, make_fabric: Callable[..., Fabric]
    ) -> None:
        super_tile = self._make_super_tile("SUPER_X", ["SUB_A"])
        fabric = make_fabric(super_tile_dic={"SUPER_X": super_tile})

        assert fabric.get_super_tile_containing("OTHER") is None

    def test_returns_none_without_supertiles(
        self, make_fabric: Callable[..., Fabric]
    ) -> None:
        fabric = make_fabric()

        assert fabric.get_super_tile_containing("ANY") is None


@pytest.mark.parametrize(
    ("source", "destination", "expected"),
    [
        pytest.param("N1BEG", "N1END", ("N1BEG", "N1END"), id="both_named"),
        pytest.param("NULL", "N1END", ("N1BEG", "N1END"), id="null_source"),
        pytest.param("S1BEG", "NULL", ("S1BEG", "S1END"), id="null_destination"),
        pytest.param("Xout", "NULL", ("Xout", "Xout"), id="unpaired"),
    ],
)
def test_resolve_wire_pair(
    source: str, destination: str, expected: tuple[str, str]
) -> None:
    """A NULL channel end is filled from the known channel pairs."""
    pairs = [("N1BEG", "N1END"), ("S1BEG", "S1END")]

    assert resolve_wire_pair(pairs, source, destination) == expected


def test_fabric_puts_tile_ports_in_channel_order() -> None:
    """Constructing a fabric sorts each tile's ports by direction, then channel."""

    def tile(name: str, rows: list[str]) -> Tile:
        return make_empty_tile(
            name, [port for row in rows for port in parse_port_line(row)[0]]
        )

    # `T` names only the S2END/S2MID ends; `U` above declares their sources.
    upper = tile("U", ["SOUTH,S2BEGb,0,1,S2END,8", "SOUTH,S2BEG,0,1,S2MID,8"])
    middle = tile(
        "T",
        [
            "SOUTH,NULL,0,1,S2END,8",
            "SOUTH,NULL,0,1,S2MID,8",
            "SOUTH,S1BEG,0,1,S1END,4",
            "NORTH,N1BEG,0,-1,N1END,4",
            "NORTH,Co,0,-1,Ci,1",
        ],
    )

    make_fabric_from_grid([[upper], [middle], [tile("V", [])]])

    # S2MID and S2END sort as their sources S2BEG and S2BEGb, not by own name.
    assert [p.name for p in middle.ports_info if not p.name_is_null] == [
        "Co",
        "Ci",
        "N1BEG",
        "N1END",
        "S1BEG",
        "S1END",
        "S2MID",
        "S2END",
    ]


class TestTileLookup:
    """Resolve names to tiles, supertiles, or a clear failure."""

    @staticmethod
    def _make_super_tile(name: str) -> SuperTile:
        tiles = [make_empty_tile("SUB_A")]
        tile_map: list[list[Tile | None]] = [list(tiles)]
        return SuperTile(
            name=name,
            tileDir=Path(),
            tiles=tiles,
            tileMap=tile_map,
            config_mem=empty_config_mem(Path("ConfigMem.csv")),
        )

    @pytest.mark.parametrize("dict_name", ["tileDic", "unusedTileDic"])
    def test_finds_tile_in_used_and_unused(
        self, make_fabric: Callable[..., Fabric], dict_name: str
    ) -> None:
        tile = make_empty_tile("LUT")
        fabric = make_fabric(**{dict_name: {"LUT": tile}})

        assert fabric.getTileByName("LUT") is tile

    def test_finds_supertile(self, make_fabric: Callable[..., Fabric]) -> None:
        super_tile = self._make_super_tile("SUPER_X")
        fabric = make_fabric(super_tile_dic={"SUPER_X": super_tile})

        assert fabric.getTileByName("SUPER_X") is super_tile

    def test_missing_name_reports_the_tile_not_the_supertile(
        self, make_fabric: Callable[..., Fabric]
    ) -> None:
        """A name that is neither must not surface as a missing supertile."""
        fabric = make_fabric(tileDic={"LUT": make_empty_tile("LUT")})

        with pytest.raises(KeyError, match="Tile NOPE not found in fabric"):
            fabric.getTileByName("NOPE")


@pytest.mark.parametrize(
    ("tile_map", "grid", "match"),
    [
        pytest.param(
            [["A"], ["B"]],
            [["A", "A"], ["B", "C"]],
            "Tile A at X1Y0 belongs to a supertile",
            id="unrelated_tile_below",
        ),
        pytest.param(
            [["A"], ["B"]],
            [["A"], ["B"], ["B"]],
            "Tile B at X0Y2 belongs to a supertile",
            id="lone_subtile",
        ),
        pytest.param(
            [["A"], ["A"]],
            [["A"], ["A"], ["A"]],
            "Tile A at X0Y1 is inside 2 overlapping",
            id="overlapping_placements",
        ),
    ],
)
def test_supertile_cells_need_exactly_one_complete_placement(
    make_fabric: Callable[..., Fabric],
    tile_map: list[list[str]],
    grid: list[list[str]],
    match: str,
) -> None:
    """Each supertile cell lies in exactly one placement that matches its map."""
    sub_names = {name for row in tile_map for name in row}
    tiles = {name: make_empty_tile(name) for row in grid for name in row}
    for name in sub_names:
        tiles[name].partOfSuperTile = True
    super_tile = SuperTile(
        name="ST",
        tileDir=Path(),
        tiles=[tiles[name] for name in sorted(sub_names)],
        tileMap=[[tiles[name] for name in row] for row in tile_map],
        config_mem=empty_config_mem(Path("ConfigMem.csv")),
    )

    with pytest.raises(InvalidFabricDefinition, match=match):
        make_fabric(
            tile=[[tiles[name] for name in row] for row in grid],
            numberOfRows=len(grid),
            numberOfColumns=len(grid[0]),
            tileDic=tiles,
            super_tile_dic={"ST": super_tile},
        )


@pytest.fixture(params=list(Origin), ids=lambda o: o.value)
def north_over_south(
    request: pytest.FixtureRequest, make_fabric: Callable[..., Fabric]
) -> Fabric:
    """A one-column fabric with `NORTH_TILE` above `SOUTH_TILE`, stored per origin."""
    origin: Origin = request.param
    south = make_empty_tile("SOUTH_TILE", pin_order_config={})
    north = make_empty_tile("NORTH_TILE", pin_order_config={})
    rows = [[south], [north]] if origin is Origin.BOTTOM_LEFT else [[north], [south]]
    return make_fabric(
        tile=rows,
        numberOfRows=2,
        numberOfColumns=1,
        origin=origin,
        tileDic={"SOUTH_TILE": south, "NORTH_TILE": north},
    )


class TestFabricRepr:
    """`Fabric.__repr__` must print the grid north-first, matching the CSV."""

    def test_grid_prints_north_row_before_south_row(
        self, north_over_south: Fabric
    ) -> None:
        """Whichever row storage puts first, the repr prints north first."""
        lines = repr(north_over_south).splitlines()
        grid_lines = [
            line for line in lines if line.startswith(("NORTH_TILE", "SOUTH_TILE"))
        ]

        assert len(grid_lines) == 2
        assert grid_lines[0].startswith("NORTH_TILE")
        assert grid_lines[1].startswith("SOUTH_TILE")


class TestRowTraversalOrder:
    """External ports vectorise from the physical south row, whatever y it is."""

    def test_south_first_starts_at_the_southern_tile(
        self, north_over_south: Fabric
    ) -> None:
        """The first index names the south tile under either origin.

        Any generator that hardcodes one direction agrees with the other only
        under the origin it was written for, which silently mirrors the
        wrapper it has to match.
        """
        fabric = north_over_south
        order = list(fabric.rows_south_first)
        south, north = fabric.tile[order[0]][0], fabric.tile[order[-1]][0]
        assert south is not None
        assert south.name == "SOUTH_TILE"
        assert north is not None
        assert north.name == "NORTH_TILE"
        assert order == list(reversed(fabric.rows_north_first))
