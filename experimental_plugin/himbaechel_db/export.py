"""Map a FABulous fabric to the Himbächel routing graph."""

from collections import defaultdict
from dataclasses import dataclass
from string import ascii_uppercase

import networkx as nx

from fabulous.custom_exception import PluginError
from fabulous.fabric_cad.gen_npnr_model import (
    DUMMY_PIP_DELAY,
    PIP_DELAY_SCALE,
    npnr_bel_type,
    placeholder_bel_timing,
)
from fabulous.fabric_cad.timing_model.fabulous_timing_model_interface import (
    FABulousTimingModelInterface,
)
from fabulous.fabric_cad.timing_model.models import TimingModelTarget
from fabulous.fabric_definition.bel import Bel
from fabulous.fabric_definition.define import (
    IO,
    SWITCH_MATRIX_CONSTANTS,
    Direction,
)
from fabulous.fabric_definition.fabric import Fabric
from fabulous.fabric_definition.port import TilePort
from fabulous.fabric_definition.supertile import SuperTile
from fabulous.fabric_definition.switch_matrix import SwitchMatrix
from fabulous.fabric_definition.tile import Tile

from .database import PIP_CLASS, FabulousChip, PinType, TileType
from .names import fasm_names_file
from .timing import add_cell_timing

_CONSTANTS = {
    wire: "0" if wire.startswith("GND") else "1" for wire in SWITCH_MATRIX_CONSTANTS
}
_PIN_TYPES = {
    IO.INPUT: PinType.INPUT,
    IO.OUTPUT: PinType.OUTPUT,
    IO.INOUT: PinType.INOUT,
}
_USER_CLOCK_WIRE = "$UserCLK"
_GLOBAL_TILE = (0, 0)
_CONSTANT_DRIVERS = (("GND_DRV", "GND"), ("VCC_DRV", "VCC"))


@dataclass(frozen=True)
class _Location:
    """The contents of one grid location, with any supertile logic merged in."""

    bels: list[Bel]
    matrices: list[SwitchMatrix]
    ports: list[TilePort]


def _merge_location(tile: Tile | None, supertile: SuperTile | None) -> _Location:
    """Merge a tile with the supertile whose master tile it is."""
    location = _Location(bels=[], matrices=[], ports=[])
    if tile is not None:
        location.bels.extend(tile.bels)
        location.matrices.append(tile.switch_matrix)
        location.ports.extend(tile.ports_info)
    if supertile is not None:
        location.bels.extend(supertile.bels)
        if supertile.switch_matrix is not None:
            location.matrices.append(supertile.switch_matrix)
    return location


def _add_global_bels(
    chip: FabulousChip, tile_type: TileType, *, first_z: int, use_user_clock: bool
) -> None:
    """Add the BELs that drive the user clock and the constant nets."""
    drivers = [(bel, bel, wire, wire) for bel, wire in _CONSTANT_DRIVERS]
    if use_user_clock:
        drivers.insert(0, ("CLK", "Global_Clock", "CLK", _USER_CLOCK_WIRE))
    for z, (name, bel_type, pin, wire) in enumerate(drivers, start=first_z):
        if not tile_type.has_wire(wire):
            tile_type.create_wire(wire, const_value=_CONSTANTS.get(wire, ""))
        driver = chip.add_bel(tile_type, name, bel_type, z=z)
        chip.add_pin(tile_type, driver, pin=pin, wire=wire, direction=PinType.OUTPUT)


def _create_tile_type(
    chip: FabulousChip,
    *,
    name: str,
    location: _Location,
    fixed_wires: tuple[str, ...],
    use_user_clock: bool,
    has_global_bels: bool,
) -> list[tuple[str, str]]:
    """Create a tile type and return its external `(wire, BEL)` pads."""
    tile_type = chip.create_tile_type(name)

    pips: dict[tuple[str, str], None] = {}
    for matrix in location.matrices:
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
    for z, bel in enumerate(location.bels):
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

    if has_global_bels:
        _add_global_bels(
            chip,
            tile_type,
            first_z=len(location.bels),
            use_user_clock=use_user_clock,
        )

    port_counts = tuple(
        sum(port.wire_direction == side for port in location.ports)
        for side in (Direction.NORTH, Direction.EAST, Direction.SOUTH, Direction.WEST)
    )
    chip.set_tile_metadata(
        tile_type, bel_count=len(location.bels), port_counts=port_counts
    )
    return pads


def generate_chipdb(
    fabric: Fabric,
    delay_model: FABulousTimingModelInterface | None,
    _target: TimingModelTarget,
    *,
    fasm_names: bool,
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

    use_user_clock = not fabric.disable_user_clk
    real_bel_count = 0
    cell_bels: dict[str, Bel] = {}
    tile_types: dict[
        tuple[str | None, str | None, tuple[str, ...], bool],
        tuple[str, list[tuple[str, str]]],
    ] = {}
    for y, row in enumerate(fabric.tile):
        for x, tile in enumerate(row):
            supertile = supertiles.get((x, y))
            location = _merge_location(tile, supertile)
            has_global_bels = (x, y) == _GLOBAL_TILE
            tile_name = None if tile is None else tile.name
            supertile_name = None if supertile is None else supertile.name
            wires = tuple(sorted(fixed_wires[x, y]))
            key = tile_name, supertile_name, wires, has_global_bels
            if key not in tile_types:
                name = f"{tile_name or 'NULL'}_{len(tile_types)}"
                pads = _create_tile_type(
                    chip,
                    name=name,
                    location=location,
                    fixed_wires=wires,
                    use_user_clock=use_user_clock,
                    has_global_bels=has_global_bels,
                )
                tile_types[key] = name, pads
            name, pads = tile_types[key]
            chip.set_tile_type(x, y, name)
            real_bel_count += len(location.bels)
            for bel in location.bels:
                cell_bels.setdefault(npnr_bel_type(bel), bel)
            for wire, bel_name in pads:
                chip.add_pad(tile_loc=f"X{x}Y{y}", wire=wire, bel=bel_name)

    if real_bel_count == 0:
        raise PluginError("The Himbächel chip database requires at least one BEL.")
    for cell_type, bel in cell_bels.items():
        add_cell_timing(chip, cell_type, placeholder_bel_timing(bel))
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
    chip_data = chip.to_bytes(bel_count=real_bel_count)
    artifacts: dict[str, str | bytes] = {"chipdb-fabulous.bin": chip_data}
    if fasm_names:
        artifacts["fasm-names.json"] = fasm_names_file(
            chip_data, chip=chip, fabric=fabric
        )
    return artifacts
