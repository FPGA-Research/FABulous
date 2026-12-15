"""Tests for the timing fields of the fabric model."""

from collections.abc import Callable
from copy import deepcopy
from dataclasses import replace
from pathlib import Path

import pytest

from fabulous.fabric_definition.define import Direction
from fabulous.fabric_definition.fabric import Fabric
from fabulous.fabric_definition.switch_matrix import SwitchMatrix, SwitchPip
from fabulous.fabric_definition.timing import ns
from fabulous.fabric_definition.wire import Wire
from tests.conftest import make_empty_tile, make_fabric_from_grid


def _switch_matrix_pair() -> tuple[SwitchMatrix, SwitchMatrix]:
    """Return a switch matrix without pip delays and a copy of it with them."""
    untimed = SwitchMatrix(matrix_file=Path(), connections={"Y": ["A"]})
    return untimed, replace(untimed, pip_delays={SwitchPip("A", "Y"): ns(0.5)})


def _wire_pair() -> tuple[Wire, Wire]:
    """Return a wire without delay and a copy of it with a delay."""
    untimed = Wire(Direction.JUMP, "A0", 0, 0, "B0", "", "")
    return untimed, replace(untimed, delay=ns(0.25))


def _fabric_pair() -> tuple[Fabric, Fabric]:
    """Return a fabric without clock arrival and a copy of it with one."""
    untimed = make_fabric_from_grid([[make_empty_tile("LUT", pin_order_config={})]])
    timed = deepcopy(untimed)
    timed.clock_arrival = ns(1.0)
    return untimed, timed


@pytest.mark.parametrize(
    "pair",
    [_switch_matrix_pair, _wire_pair, _fabric_pair],
    ids=["switch-matrix", "wire", "fabric"],
)
def test_timing_is_not_part_of_model_equality(
    pair: Callable[[], tuple[object, object]],
) -> None:
    """Two model objects that differ only in their timing compare equal."""
    untimed, timed = pair()

    assert untimed == timed


def test_wire_delay_is_not_part_of_the_hash() -> None:
    """De-duplicating a tile's wires treats a timed wire as its untimed copy."""
    untimed, timed = _wire_pair()

    assert hash(untimed) == hash(timed)
    assert list(dict.fromkeys([untimed, timed])) == [untimed]


def test_fabric_has_timing_once_timing_is_set() -> None:
    """A parsed fabric is untimed until `set_timing` runs on it."""
    tile = make_empty_tile("LUT", pin_order_config={})
    tile.switch_matrix = SwitchMatrix(matrix_file=Path(), connections={"Y": ["A"]})
    fabric = make_fabric_from_grid([[tile]])
    assert not fabric.has_timing

    fabric.set_timing(
        tile_arcs={"LUT": []},
        tile_pip_delays={"LUT": {SwitchPip("A", "Y"): ns(0.5)}},
        super_tile_arcs={},
        super_tile_pip_delays={},
        clock_arrival=ns(1.0),
    )

    assert fabric.has_timing
    assert fabric.tile[0][0].switch_matrix.pip_delays == {SwitchPip("A", "Y"): ns(0.5)}


@pytest.mark.parametrize(
    ("pip_delays", "error"),
    [(None, "has no pip delays"), ({}, "No delay for")],
    ids=["unset", "missing-pip"],
)
def test_get_pip_delay_rejects_a_pip_without_delay(
    pip_delays: dict | None, error: str
) -> None:
    """A switch pip with no delay is an error, not a default delay."""
    matrix = SwitchMatrix(
        matrix_file=Path(), connections={"Y": ["A"]}, pip_delays=pip_delays
    )

    with pytest.raises(ValueError, match=error):
        matrix.get_pip_delay(SwitchPip("A", "Y"))


def test_get_delay_rejects_a_wire_without_delay() -> None:
    """A wire with no delay is an error."""
    untimed, timed = _wire_pair()

    with pytest.raises(ValueError, match=r"Wire A0-X0Y0>B0 .* has no delay"):
        untimed.get_delay()
    assert timed.get_delay() == ns(0.25)


def test_get_clock_arrival_rejects_an_untimed_fabric() -> None:
    """A fabric without timing has no clock arrival to report."""
    untimed, timed = _fabric_pair()

    with pytest.raises(ValueError, match="has no clock arrival"):
        untimed.get_clock_arrival()
    assert timed.get_clock_arrival() == ns(1.0)


def test_switch_matrix_pips_follow_connections_order() -> None:
    """Pips are yielded per mux output, each input in `connections` order."""
    matrix = SwitchMatrix(matrix_file=Path(), connections={"Y": ["A", "B"], "Z": ["C"]})

    assert list(matrix.pips()) == [
        SwitchPip("A", "Y"),
        SwitchPip("B", "Y"),
        SwitchPip("C", "Z"),
    ]
