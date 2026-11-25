"""Map a FABulous fabric to the Himbächel routing graph."""

from collections import defaultdict
from itertools import product
from string import ascii_uppercase
from typing import TYPE_CHECKING

import networkx as nx

from fabulous.custom_exception import PluginError
from fabulous.fabric_cad.gen_npnr_model import (
    CARRY_CICO_DELAY,
    CARRY_I_DELAY,
    DUMMY_PIP_DELAY,
    FF_CLK_TO_Q,
    FF_HOLD,
    FF_SETUP,
    IO_CLK_TO_OUT,
    IO_HOLD,
    IO_SETUP,
    LUT_DELAY,
    PIP_DELAY_SCALE,
    npnr_bel_type,
)
from fabulous.fabric_definition.define import IO, Direction

from .database import PIP_CLASS, ClockEdge, FabulousChip, PinType, TimingValue

if TYPE_CHECKING:
    from fabulous.fabric_cad.timing_model.FABulous_timing_model_interface import (
        FABulousTimingModelInterface,
    )
    from fabulous.fabric_cad.timing_model.models import TimingModelTarget
    from fabulous.fabric_definition.bel import Bel
    from fabulous.fabric_definition.fabric import Fabric
    from fabulous.fabric_definition.supertile import SuperTile
    from fabulous.fabric_definition.tile import Tile

_CONSTANTS = {"GND": "0", "GND0": "0", "VCC": "1", "VCC0": "1", "VDD": "1", "VDD0": "1"}
_PIN_TYPES = {
    IO.INPUT: PinType.INPUT,
    IO.OUTPUT: PinType.OUTPUT,
    IO.INOUT: PinType.INOUT,
}
_USER_CLOCK_WIRE = "$UserCLK"
_GLOBAL_TILE = (0, 0)
_GLOBAL_TILE_TYPE = "GLOBAL"
_CONSTANT_DRIVERS = (("GND_DRV", "GND"), ("VCC_DRV", "VCC"))
_LOGIC_CELL = "FABULOUS_LC"
_LUT_INPUTS = ("I0", "I1", "I2", "I3")
_CLOCK_PIN = "CLK"


def _create_tile_type(
    chip: FabulousChip,
    *,
    name: str,
    tile: "Tile | None",
    supertile: "SuperTile | None",
    fixed_wires: tuple[str, ...],
    use_user_clock: bool,
) -> list[tuple[str, str]]:
    """Create a tile type and return its external `(wire, BEL)` pads."""
    tile_type = chip.create_tile_type(name)
    bels = [] if tile is None else list(tile.bels)
    matrices = [] if tile is None else [tile.switch_matrix]
    if supertile is not None:
        bels.extend(supertile.bels)
        if supertile.switch_matrix is not None:
            matrices.append(supertile.switch_matrix)

    pips: dict[tuple[str, str], None] = {}
    for matrix in matrices:
        if matrix.hdl_config_bits is not None:
            raise PluginError(
                f"Himbächel needs a CSV or list switch matrix: {matrix.matrix_file}"
            )
        for sink, sources in matrix.connections.items():
            pips.update(dict.fromkeys((source, sink) for source in sources))

    wires = dict.fromkeys(fixed_wires)
    for source, sink in pips:
        wires[source] = wires[sink] = None
    for wire in wires:
        tile_type.create_wire(wire, const_value=_CONSTANTS.get(wire, ""))
    for source, sink in pips:
        tile_type.create_pip(source, sink, timing_class=PIP_CLASS)

    pads: list[tuple[str, str]] = []
    for z, bel in enumerate(bels):
        bel_name = ascii_uppercase[z] if z < len(ascii_uppercase) else f"BEL{z}"
        db_bel = chip.add_bel(tile_type, bel_name, npnr_bel_type(bel), z=z)
        bel_ports = (
            bel.input_ports
            + bel.output_ports
            + bel.external_input_ports
            + bel.external_output_ports
        )
        for port in bel_ports:
            for wire in port.expand():
                pin = wire.removeprefix(bel.prefix)
                chip.add_pin(
                    tile_type,
                    db_bel,
                    pin=pin,
                    wire=wire,
                    direction=_PIN_TYPES[port.io_direction],
                )
                if port.external:
                    pads.append((wire, bel_name))
        for pin, direction in bel.shared_port:
            if pin == "UserCLK":
                continue
            chip.add_pin(
                tile_type,
                db_bel,
                pin=pin,
                wire=pin,
                direction=_PIN_TYPES[direction],
                shared=True,
            )
        if use_user_clock and bel.with_user_clk:
            chip.add_pin(
                tile_type,
                db_bel,
                pin="CLK",
                wire=_USER_CLOCK_WIRE,
                direction=PinType.INPUT,
            )

    tile_ports = [] if tile is None else tile.ports_info
    port_counts = tuple(
        sum(port.wire_direction == side for port in tile_ports)
        for side in (Direction.NORTH, Direction.EAST, Direction.SOUTH, Direction.WEST)
    )
    chip.set_tile_metadata(tile_type, bel_count=len(bels), port_counts=port_counts)
    return pads


def _create_global_tile_type(chip: FabulousChip, *, use_user_clock: bool) -> None:
    """Create the tile type of the global clock and constant driver BELs."""
    tile_type = chip.create_tile_type(_GLOBAL_TILE_TYPE)
    if use_user_clock:
        clock = chip.add_bel(tile_type, "CLK", "Global_Clock", z=0)
        chip.add_pin(
            tile_type,
            clock,
            pin="CLK",
            wire=_USER_CLOCK_WIRE,
            direction=PinType.OUTPUT,
        )
    for z, (bel_type, wire) in enumerate(_CONSTANT_DRIVERS, start=1):
        tile_type.create_wire(wire, const_value=_CONSTANTS[wire])
        driver = chip.add_bel(tile_type, bel_type, bel_type, z=z)
        chip.add_pin(tile_type, driver, pin=wire, wire=wire, direction=PinType.OUTPUT)
    chip.set_tile_metadata(tile_type, bel_count=0, port_counts=(0, 0, 0, 0))


def _ps(ns: float) -> TimingValue:
    """Convert a delay in ns to a dbgen timing value in ps."""
    return TimingValue(round(ns * 1000))


def timing_variant(cell_type: str, features: dict[str, bool]) -> str:
    """Name a cell timing variant by its type and enabled features, sorted."""
    return cell_type + "".join(
        f"_{name}" for name in sorted(features) if features[name]
    )


def _add_logic_cell_timing(chip: FabulousChip) -> None:
    """Add the `FABULOUS_LC` arcs for every `FF` and `I0MUX` combination."""
    for ff, i0mux in product((False, True), repeat=2):
        cell = chip.add_cell_timing(
            timing_variant(_LOGIC_CELL, {"FF": ff, "I0MUX": i0mux})
        )
        cell.add_comb_arc("Ci", "Co", _ps(CARRY_CICO_DELAY))
        cell.add_comb_arc("I1", "Co", _ps(CARRY_I_DELAY))
        cell.add_comb_arc("I2", "Co", _ps(CARRY_I_DELAY))
        data_inputs = (*_LUT_INPUTS, "Ci") if i0mux else _LUT_INPUTS
        for pin in data_inputs:
            if ff:
                cell.add_setup_hold(
                    _CLOCK_PIN, pin, ClockEdge.RISING, _ps(FF_SETUP), _ps(FF_HOLD)
                )
            else:
                cell.add_comb_arc(pin, "O", _ps(LUT_DELAY))
        if ff:
            cell.add_clock_out(_CLOCK_PIN, "O", ClockEdge.RISING, _ps(FF_CLK_TO_Q))


def _add_io_timing(chip: FabulousChip, cell_type: str, bel: "Bel") -> None:
    """Add the registered arcs of an `InPass4` or `OutPass4` cell type."""
    pins = [
        wire.removeprefix(bel.prefix)
        for port in bel.input_ports + bel.output_ports
        for wire in port.expand()
    ]
    data_pins = [pin for pin in pins if pin[0] in "IO" and pin[1:].isdigit()]
    if cell_type.startswith("OutPass4_frame_config"):
        cell = chip.add_cell_timing(cell_type)
        for pin in data_pins:
            cell.add_setup_hold(
                _CLOCK_PIN, pin, ClockEdge.RISING, _ps(IO_SETUP), _ps(IO_HOLD)
            )
    elif cell_type.startswith("InPass4_frame_config"):
        cell = chip.add_cell_timing(cell_type)
        for pin in data_pins:
            cell.add_clock_out(_CLOCK_PIN, pin, ClockEdge.RISING, _ps(IO_CLK_TO_OUT))


def generate_chipdb(
    fabric: "Fabric",
    delay_model: "FABulousTimingModelInterface | None",
    _target: "TimingModelTarget",
) -> dict[str, str | bytes]:
    """Export a fabric as a binary Himbächel chip database."""
    if delay_model is not None:
        raise PluginError(
            "The Himbächel exporter does not support characterized timing."
        )
    if fabric.multi_clk_domains:
        raise PluginError("The Himbächel exporter requires a single user clock domain.")

    width, height = fabric.number_of_columns, fabric.number_of_rows
    chip = FabulousChip(
        name=fabric.name,
        width=width,
        height=height,
        pip_delay_ps=round(DUMMY_PIP_DELAY * PIP_DELAY_SCALE * 1000),
    )

    supertiles: dict[tuple[int, int], SuperTile] = {}
    for x, y, supertile in fabric.iter_super_tile_placements():
        dx, dy = supertile.get_master_tile_coords()
        supertiles[x + dx, y + dy] = supertile

    fixed_graph = nx.Graph()
    fixed_wires: dict[tuple[int, int], set[str]] = defaultdict(set)
    for y, row in enumerate(fabric.tile):
        for x, tile in enumerate(row):
            if tile is None:
                continue
            for wire in tile.wire_list:
                dx, dy = x + wire.x_offset, y + wire.y_offset
                if not (0 <= dx < width and 0 <= dy < height):
                    raise PluginError(
                        f"Wire {wire} at X{x}Y{y} ends outside the fabric."
                    )
                fixed_graph.add_edge((x, y, wire.source), (dx, dy, wire.destination))
                fixed_wires[x, y].add(wire.source)
                fixed_wires[dx, dy].add(wire.destination)

    global_x, global_y = _GLOBAL_TILE
    if (
        fabric.tile[global_y][global_x] is not None
        or _GLOBAL_TILE in supertiles
        or fixed_wires[_GLOBAL_TILE]
    ):
        raise PluginError(
            f"Tile X{global_x}Y{global_y} must be NULL to hold the global clock "
            "and constant drivers."
        )

    use_user_clock = not fabric.disable_user_clk
    real_bel_count = 0
    cell_bels: dict[str, Bel] = {}
    tile_types: dict[
        tuple[str | None, str | None, tuple[str, ...]],
        tuple[str, list[tuple[str, str]]],
    ] = {}
    for y, row in enumerate(fabric.tile):
        for x, tile in enumerate(row):
            if (x, y) == _GLOBAL_TILE:
                continue
            supertile = supertiles.get((x, y))
            tile_name = None if tile is None else tile.name
            supertile_name = None if supertile is None else supertile.name
            wires = tuple(sorted(fixed_wires[x, y]))
            key = tile_name, supertile_name, wires
            if key not in tile_types:
                name = f"{tile_name or 'NULL'}_{len(tile_types)}"
                pads = _create_tile_type(
                    chip,
                    name=name,
                    tile=tile,
                    supertile=supertile,
                    fixed_wires=wires,
                    use_user_clock=use_user_clock,
                )
                tile_types[key] = name, pads
            name, pads = tile_types[key]
            chip.set_tile_type(x, y, name)
            location_bels = [
                *([] if tile is None else tile.bels),
                *([] if supertile is None else supertile.bels),
            ]
            real_bel_count += len(location_bels)
            for bel in location_bels:
                cell_bels.setdefault(npnr_bel_type(bel), bel)
            for wire, bel_name in pads:
                chip.add_pad(tile_loc=f"X{x}Y{y}", wire=wire, bel=bel_name)

    if real_bel_count == 0:
        raise PluginError("The Himbächel chip database requires at least one BEL.")
    for cell_type, bel in cell_bels.items():
        if cell_type == _LOGIC_CELL:
            _add_logic_cell_timing(chip)
        else:
            _add_io_timing(chip, cell_type, bel)
    _create_global_tile_type(chip, use_user_clock=use_user_clock)
    chip.set_tile_type(global_x, global_y, _GLOBAL_TILE_TYPE)
    for component in nx.connected_components(fixed_graph):
        if len(component) > 1:
            chip.add_fixed_node(component)
    if use_user_clock:
        chip.add_fixed_node(
            {
                (x, y, _USER_CLOCK_WIRE)
                for y in range(height)
                for x in range(width)
                if chip.tile_type_at(x, y).has_wire(_USER_CLOCK_WIRE)
            }
        )
    return {"chipdb-fabulous.bin": chip.to_bytes(bel_count=real_bel_count)}
