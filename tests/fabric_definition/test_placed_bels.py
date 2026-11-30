"""Tests for the places of BELs in the fabric grid."""

from pathlib import Path

import pytest

from fabulous.fabric_definition.configmem import empty_config_mem
from fabulous.fabric_definition.define import IO
from fabulous.fabric_definition.fabric import Fabric
from fabulous.fabric_definition.supertile import SuperTile
from fabulous.fabric_definition.tile import Tile
from tests.conftest import make_empty_tile, make_fabric_from_grid, make_muladd_bel


def lut_tile() -> Tile:
    """Return a tile `LUT` with two BELs of its own."""
    tile = make_empty_tile("LUT", pin_order_config={})
    tile.bels = [
        make_muladd_bel([("LA_I", IO.INPUT)], prefix="LA_"),
        make_muladd_bel([("LB_I", IO.INPUT)], prefix="LB_"),
    ]
    return tile


def super_tile(name: str, prefixes: list[str]) -> SuperTile:
    """Return a supertile of one `LUT` tile with one BEL per prefix."""
    member = lut_tile()
    return SuperTile(
        name=name,
        tile_dir=Path(),
        tiles=[member],
        tile_map=[[member]],
        bels=[make_muladd_bel([(f"{p}I", IO.INPUT)], prefix=p) for p in prefixes],
        config_mem=empty_config_mem(Path(f"{name}_ConfigMem.csv")),
    )


@pytest.fixture
def fabric() -> Fabric:
    """Return two `LUT` tiles, each the master of a supertile `A` and `B`."""
    fabric = make_fabric_from_grid([[lut_tile(), lut_tile()]])
    fabric.super_tile_dic = {
        "A": super_tile("A", ["SA_"]),
        "B": super_tile("B", ["SB0_", "SB1_"]),
    }
    return fabric


def test_tile_bels_take_z_in_tile_order(fabric: Fabric) -> None:
    """A tile's own BELs are Z 0 onwards, lettered `A`, `B`, ..."""
    placed = fabric.placed_tile_bels(1, 0)

    assert [(p.bel.prefix, p.x, p.y, p.z, p.letter) for p in placed] == [
        ("LA_", 1, 0, 0, "A"),
        ("LB_", 1, 0, 1, "B"),
    ]


def test_placed_tile_bels_rejects_an_empty_grid_cell() -> None:
    """There are no BELs to place where the grid holds no tile."""
    fabric = make_fabric_from_grid([[lut_tile(), None]])

    with pytest.raises(ValueError, match="holds no tile at X1Y0"):
        fabric.placed_tile_bels(1, 0)


def test_supertiles_on_one_master_take_consecutive_z(fabric: Fabric) -> None:
    """Supertile BELs follow the master's own BELs and earlier supertiles'."""
    letters = [
        (placement.super_tile.name, p.x, p.y, p.letter)
        for placement in fabric.super_tile_placements()
        for p in placement.bels
    ]

    assert letters == [
        ("A", 0, 0, "C"),
        ("A", 1, 0, "C"),
        ("B", 0, 0, "D"),
        ("B", 0, 0, "E"),
        ("B", 1, 0, "D"),
        ("B", 1, 0, "E"),
    ]


def test_one_supertile_keeps_the_z_of_the_whole_fabric(fabric: Fabric) -> None:
    """Asking for one supertile does not move its BELs to the master's end."""
    placements = fabric.super_tile_placements(fabric.super_tile_dic["B"])

    assert [(pl.x, [p.letter for p in pl.bels]) for pl in placements] == [
        (0, ["D", "E"]),
        (1, ["D", "E"]),
    ]
    assert all(pl.master_tile is fabric.tile[0][pl.x] for pl in placements)


def test_placed_bels_are_the_fabric_bel_objects(fabric: Fabric) -> None:
    """A placed BEL is the model's own BEL, so timing set on it is seen."""
    st = fabric.super_tile_dic["A"]
    (placement, _) = fabric.super_tile_placements(st)

    assert placement.bels[0].bel is st.bels[0]
    tile = fabric.tile[0][0]
    assert tile is not None
    assert fabric.placed_tile_bels(0, 0)[0].bel is tile.bels[0]
