"""Tests for Tile methods — notably pin-count and min-die-area computation."""

from decimal import Decimal
from pathlib import Path

import pytest

from fabulous.fabric_definition.configmem import empty_config_mem
from fabulous.fabric_definition.define import IO, Direction, Side
from fabulous.fabric_definition.port import TilePort
from fabulous.fabric_definition.switch_matrix import SwitchMatrix
from fabulous.fabric_definition.tile import Tile


def _mk_tile(ports: list[TilePort]) -> Tile:
    """Construct a Tile with only ports_info set — enough for get_port_count tests."""
    return Tile(
        name="T",
        ports=ports,
        bels=[],
        tile_dir=Path(),
        switch_matrix=SwitchMatrix(matrix_file=Path(), connections={}),
        config_mem=empty_config_mem(Path("ConfigMem.csv")),
        gen_ios=[],
        user_clk=False,
    )


def _directional_ports(
    direction: str,
    src: str,
    dst: str,
    wires: int,
    x_offset: int = 0,
    y_offset: int = -1,
) -> list[TilePort]:
    """Mirror parse_port_line: one OUTPUT port on `side`, one INPUT on opposite."""
    side = Side[direction]
    return [
        TilePort(
            name=src,
            io_direction=IO.OUTPUT,
            width=wires,
            side_of_tile=side,
            wire_direction=Direction[direction],
            source_name=src,
            x_offset=x_offset,
            y_offset=y_offset,
            destination_name=dst,
            wire_count=wires,
        ),
        TilePort(
            name=dst,
            io_direction=IO.INPUT,
            width=wires,
            side_of_tile=side.opposite,
            wire_direction=Direction[direction],
            source_name=src,
            x_offset=x_offset,
            y_offset=y_offset,
            destination_name=dst,
            wire_count=wires,
        ),
    ]


class TestGetPortCount:
    """``get_port_count`` must return physical pin count, not 2× the wire count."""

    @pytest.mark.parametrize(
        ("ports", "expected"),
        [
            pytest.param(
                _directional_ports("NORTH", "N1BEG", "N1END", 4), 4, id="one-direction"
            ),
            pytest.param(
                _directional_ports("NORTH", "N4BEG", "N4END", 4, y_offset=-4),
                16,
                id="distance-multiplies-wire-count",
            ),
            pytest.param(
                _directional_ports("NORTH", "N1BEG", "N1END", 4)
                + _directional_ports("SOUTH", "S1BEG", "S1END", 4, y_offset=1),
                8,
                id="opposite-directions-sum",
            ),
        ],
    )
    def test_counts_physical_pins_per_edge(
        self, ports: list[TilePort], expected: int
    ) -> None:
        tile = _mk_tile(ports)
        assert tile.get_port_count(Side.NORTH) == expected
        assert tile.get_port_count(Side.SOUTH) == expected

    def test_null_ports_excluded(self) -> None:
        # GND/VCC-like ports with NULL source count only the non-NULL side.
        port = TilePort(
            name="VCC",
            io_direction=IO.INPUT,
            width=1,
            side_of_tile=Side.ANY,
            wire_direction=Direction.JUMP,
            source_name="NULL",
            x_offset=0,
            y_offset=0,
            destination_name="VCC",
            wire_count=1,
        )
        tile = _mk_tile([port])
        assert tile.get_port_count(Side.ANY) == 1


class TestGetMinDieArea:
    """``get_min_die_area`` derives pin-limited min dimensions from get_port_count."""

    def test_pin_min_reflects_physical_pins_only(self) -> None:
        # Without the double-count bug, 4 wires on N should produce pin_min_w
        # of roughly (4 + frame_strobe_width)·thickness_mult·pitch + offset·pitch.
        ports = _directional_ports("NORTH", "N1BEG", "N1END", 4)
        tile = _mk_tile(ports)
        pitch = Decimal("0.5")
        thickness = Decimal(2)
        mw, _ = tile.get_min_die_area(
            x_pitch=pitch,
            y_pitch=pitch,
            x_pin_thickness_mult=thickness,
            y_pin_thickness_mult=thickness,
            frame_data_width=0,
            frame_strobe_width=0,
            edge_offset=2,
        )
        # 4 pins × 2 thickness + 2 offset = 10 tracks × 0.5 pitch = 5.0 um
        assert mw == Decimal("5.0")
