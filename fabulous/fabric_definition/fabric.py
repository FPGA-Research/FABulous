"""FPGA fabric definition module.

This module contains the Fabric class which represents the complete FPGA fabric
including tile layout, configuration parameters, and connectivity information. The
fabric is the top-level container for all tiles, BELs, and routing resources.
"""

import string
from collections import Counter
from collections.abc import Generator, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

from fabulous.custom_exception import InvalidFabricDefinition, InvalidState
from fabulous.fabric_definition.bel import Bel, BelArcs
from fabulous.fabric_definition.define import (
    DEFAULT_CONFIG_BIT_MODE,
    DEFAULT_DISABLE_USER_CLK,
    DEFAULT_FABRIC_NAME,
    DEFAULT_MULTI_CLK_DOMAINS,
    DEFAULT_MULTIPLEXER_STYLE,
    DEFAULT_NUMBER_OF_BRAMS,
    DEFAULT_NUMBER_OF_COLUMNS,
    DEFAULT_NUMBER_OF_ROWS,
    DEFAULT_PACKAGE,
    DEFAULT_SUPER_TILE_ENABLE,
    DEFAULT_SWITCH_MATRIX_DELAY,
    DEFAULT_SYNC_HEADER_HEX,
    DEFAULT_USER_CLK_SIDE,
    DESYNC_FLAG,
    FRAME_BITS_PER_ROW,
    FRAME_SELECT_WIDTH,
    MAX_FABRIC_COLUMNS,
    MAX_FABRIC_ROWS,
    MAX_FRAMES_PER_COL,
    ROW_SELECT_WIDTH,
    ConfigBitMode,
    Direction,
    MultiplexerStyle,
    Side,
)
from fabulous.fabric_definition.port import NULL_PORT_NAME, TilePort
from fabulous.fabric_definition.supertile import SuperTile
from fabulous.fabric_definition.switch_matrix import SwitchPip
from fabulous.fabric_definition.tile import Tile
from fabulous.fabric_definition.timing import Ns
from fabulous.fabric_definition.wire import Wire, WirePip

type Pip = SwitchPip | WirePip


@dataclass(frozen=True, slots=True)
class PlacedBel:
    """A BEL at its place in the fabric grid.

    Attributes
    ----------
    bel : Bel
        The BEL.
    x : int
        X coordinate of its tile; a supertile BEL sits in the master tile.
    y : int
        Y coordinate of its tile.
    z : int
        Its position among the BELs of that tile: the tile's own BELs first,
        then those of each supertile placed on it.
    """

    bel: Bel
    x: int
    y: int
    z: int

    @property
    def letter(self) -> str:
        """The Z position as nextpnr and the bitstream name it.

        Returns
        -------
        str
            `A` for Z 0, `B` for Z 1, and so on.
        """
        return string.ascii_uppercase[self.z]


@dataclass(frozen=True, slots=True)
class SuperTilePlacement:
    """One placement of a supertile type in the fabric grid.

    Attributes
    ----------
    super_tile : SuperTile
        The supertile type.
    master_tile : Tile
        The grid tile at the supertile's master position, which holds its BELs.
    x : int
        X coordinate of the master tile.
    y : int
        Y coordinate of the master tile.
    bels : list[PlacedBel]
        The supertile's BELs at this placement, in `SuperTile.bels` order.
    """

    super_tile: SuperTile
    master_tile: Tile
    x: int
    y: int
    bels: list[PlacedBel]


def resolve_wire_pair(
    pairs: list[tuple[str, str]], source_name: str, destination_name: str
) -> tuple[str, str]:
    """Return a channel's `(source, destination)` names with a NULL end filled.

    A terminal tile names only its own end of a channel and leaves the other end
    `NULL`. The missing end is looked up in `pairs`, the `(source, destination)`
    names of channels whose both ends are known; a name without a pair is taken
    to be the same at both ends.

    Parameters
    ----------
    pairs : list[tuple[str, str]]
        Known `(source, destination)` channel name pairs.
    source_name : str
        The channel's source name, or `NULL`.
    destination_name : str
        The channel's destination name, or `NULL`.

    Returns
    -------
    tuple[str, str]
        The source and destination names of the channel.
    """
    if source_name == NULL_PORT_NAME:
        source_of = {dst: src for src, dst in pairs}
        return source_of.get(destination_name, destination_name), destination_name
    if destination_name == NULL_PORT_NAME:
        return source_name, dict(pairs).get(source_name, source_name)
    return source_name, destination_name


@dataclass
class Fabric:
    """Store the configuration of a fabric.

    All the information is parsed from the CSV file.

    Attributes
    ----------
    fabric_dir : Path
        The path to the fabric config file
    tile : list[list[Tile | None]]
        The tile map of the fabric
    name : str
        The name of the fabric
    number_of_rows : int
        The number of rows of the fabric
    number_of_columns : int
        The number of columns of the fabric
    config_bit_mode : ConfigBitMode
        The configuration bit mode of the fabric.
        Currently supports frame based or ff chain
    frame_bits_per_row : int
        The number of frame bits per row of the fabric
    max_frames_per_col : int
        The maximum number of frames per column of the fabric
    package : str
        The extra package used by the fabric. Only useful for VHDL output.
    generate_delay_in_switch_matrix : int
        The amount of delay in a switch matrix.
    multiplexer_style : MultiplexerStyle
        The style of the multiplexer used in the fabric.
        Currently supports custom or generic
    frame_select_width : int
        The width of the frame select signal.
    row_select_width : int
        The width of the row select signal.
    desync_flag : int
        The flag indicating desynchronization status,
        used to manage timing issues within the fabric.
    number_of_brams : int
        The number of BRAMs in the fabric.
    super_tile_enable : bool
        Whether the fabric has super tile.
    disable_user_clk : bool
        Whether to disable UserCLK generation in the fabric.
    user_clk_side : Side
        Side on which UserCLK enters each tile; UserCLKo leaves on the opposite
        side and feeds the next tile in that direction. Default SOUTH (S->N ladder).
    multi_clk_domains : bool
        Whether the fabric uses multiple clock domains. When True, CLK features
        are kept in the bitstream instead of being filtered out.
    sync_header_hex : str
        Hex string of the 20-byte sync header written at the start of every
        binary bitstream.
    tile_dic : dict[str, Tile]
        A dictionary of tiles used in the fabric. The key is the name of the tile and
        the value is the tile.
    super_tile_dic : dict[str, SuperTile]
        A dictionary of super tiles used in the fabric. The key is the name of the
        supertile and the value is the supertile.
    unused_tile_dic: dict[str, Tile]
        A dictionary of tiles that are not used in the fabric,
        but defined in the fabric.csv.
        The key is the name of the tile and the value is the tile.
    unused_super_tile_dic : dict[str, SuperTile]
        A dictionary of super tiles that are not used in the fabric,
        but defined in the fabric.csv.
        The key is the name of the tile and the value is the tile.
    common_wire_pair : list[tuple[str, str]]
        A list of common wire pairs in the fabric.
    clock_arrival : Ns | None
        Clock arrival at every flop, set by the placeholder timing or by
        characterisation; fabric-wide, so zero skew. None until one of them
        ran. Not part of equality.
    """

    fabric_dir: Path
    tile: list[list[Tile | None]] = field(default_factory=list)

    name: str = DEFAULT_FABRIC_NAME
    number_of_rows: int = DEFAULT_NUMBER_OF_ROWS
    number_of_columns: int = DEFAULT_NUMBER_OF_COLUMNS
    config_bit_mode: ConfigBitMode = DEFAULT_CONFIG_BIT_MODE
    frame_bits_per_row: int = FRAME_BITS_PER_ROW
    max_frames_per_col: int = MAX_FRAMES_PER_COL
    package: str = DEFAULT_PACKAGE
    generate_delay_in_switch_matrix: int = DEFAULT_SWITCH_MATRIX_DELAY
    multiplexer_style: MultiplexerStyle = DEFAULT_MULTIPLEXER_STYLE
    frame_select_width: int = FRAME_SELECT_WIDTH
    row_select_width: int = ROW_SELECT_WIDTH
    desync_flag: int = DESYNC_FLAG
    number_of_brams: int = DEFAULT_NUMBER_OF_BRAMS
    super_tile_enable: bool = DEFAULT_SUPER_TILE_ENABLE
    disable_user_clk: bool = DEFAULT_DISABLE_USER_CLK
    user_clk_side: Side = DEFAULT_USER_CLK_SIDE
    multi_clk_domains: bool = DEFAULT_MULTI_CLK_DOMAINS
    sync_header_hex: str = DEFAULT_SYNC_HEADER_HEX

    tile_dic: dict[str, Tile] = field(default_factory=dict)
    super_tile_dic: dict[str, SuperTile] = field(default_factory=dict)
    unused_tile_dic: dict[str, Tile] = field(default_factory=dict)
    unused_super_tile_dic: dict[str, SuperTile] = field(default_factory=dict)
    common_wire_pair: list[tuple[str, str]] = field(default_factory=list)
    clock_arrival: Ns | None = field(default=None, compare=False)

    def __post_init__(self) -> None:
        """Generate and get all the wire pairs in the fabric.

        The wire pair are used during model generation when some of the signals have
        source or destination of "NULL".

        The wires are used during model generation to work with wire that going cross
        tile.
        """
        if self.number_of_rows > MAX_FABRIC_ROWS:
            raise ValueError(
                "Due to bitstream limitations, "
                f"number_of_rows must be less than or equal to {MAX_FABRIC_ROWS}."
            )

        if self.number_of_columns > MAX_FABRIC_COLUMNS:
            raise ValueError(
                "Due to bitstream limitations, "
                f"number_of_columns must be less than or equal to "
                f"{MAX_FABRIC_COLUMNS}."
            )

        if self.frame_bits_per_row != FRAME_BITS_PER_ROW:
            raise ValueError(
                "Due to bitstream limitations, frame_bits_per_row must be "
                f"{FRAME_BITS_PER_ROW}."
            )

        if self.max_frames_per_col != MAX_FRAMES_PER_COL:
            raise ValueError(
                "Due to bitstream limitations, max_frames_per_col must be "
                f"{MAX_FRAMES_PER_COL}."
            )

        if self.frame_select_width != FRAME_SELECT_WIDTH:
            raise ValueError(
                "Due to bitstream limitations, frame_select_width must be "
                f"{FRAME_SELECT_WIDTH}."
            )

        if self.row_select_width != ROW_SELECT_WIDTH:
            raise ValueError(
                "Due to bitstream limitations, row_select_width must be "
                f"{ROW_SELECT_WIDTH}."
            )

        if self.desync_flag != DESYNC_FLAG:
            raise ValueError(
                f"Due to bitstream limitations, desync_flag must be {DESYNC_FLAG}."
            )

        for tile in self.tile_dic.values():
            if len(tile.bels) > 26:
                raise ValueError(
                    "Due to naming limitations, "
                    f"tile {tile.name} cannot have more than 26 BELs."
                )

        # A supertile's BELs are emitted at its master tile, sharing the BEL
        # letter space (A, B, ...) with the master tile's own BELs, so the two
        # together must fit in 26 letters.
        for super_tile in self.super_tile_dic.values():
            mx, my = super_tile.get_master_tile_coords()
            master_tile = super_tile.tile_at(mx, my)
            if len(master_tile.bels) + len(super_tile.bels) > 26:
                raise ValueError(
                    "Due to naming limitations, supertile "
                    f"{super_tile.name} and its master tile {master_tile.name} "
                    "together cannot have more than 26 BELs."
                )

        # SJUMP wires route a basic tile to a BEL hosted in its supertile's
        # master tile; they are only meaningful inside a supertile. A tile that
        # belongs to a supertile carries part_of_super_tile (set by the parser), so
        # reject any SJUMP-declaring tile that is not flagged as such.
        for row in self.tile:
            for tile in row:
                if tile is None:
                    continue
                if tile.get_sjump_ports() and not tile.part_of_super_tile:
                    raise ValueError(
                        f"Tile '{tile.name}' declares SJUMP wires but is not part "
                        "of any supertile. SJUMP wires route to a supertile-hosted "
                        "BEL and are only valid inside a supertile's tiles."
                    )

        placements_per_cell: Counter[tuple[int, int]] = Counter()
        for base_x, base_y, super_tile in self.iter_super_tile_placements():
            for local_y, st_row in enumerate(super_tile.tile_map):
                for local_x, st_tile in enumerate(st_row):
                    if st_tile is not None:
                        placements_per_cell[(base_x + local_x, base_y + local_y)] += 1
        for y, row in enumerate(self.tile):
            for x, tile in enumerate(row):
                if tile is None or not tile.part_of_super_tile:
                    continue
                placements = placements_per_cell[(x, y)]
                if placements == 0:
                    raise InvalidFabricDefinition(
                        f"Tile {tile.name} at X{x}Y{y} belongs to a supertile but "
                        "is not inside a complete placement of it. Place the whole "
                        "supertile tile map around it."
                    )
                if placements > 1:
                    raise InvalidFabricDefinition(
                        f"Tile {tile.name} at X{x}Y{y} is inside {placements} "
                        "overlapping supertile placements. Place each supertile "
                        "so that no two placements share a cell."
                    )

        for row in self.tile:
            for tile in row:
                if tile is None:
                    continue
                for port in tile.ports_info:
                    self.common_wire_pair.append(
                        (port.source_name, port.destination_name)
                    )

        self.common_wire_pair = list(dict.fromkeys(self.common_wire_pair))
        self.common_wire_pair = [
            (i, j) for i, j in self.common_wire_pair if NULL_PORT_NAME not in (i, j)
        ]

        # Order ports by channel, not CSV row, so abutting tiles list a shared edge
        # alike. Grid cells and subtiles are copies, so each is sorted. The switch
        # matrix keeps its read order, which fixes the config bit layout.
        def channel_key(port: TilePort) -> tuple[Direction, str]:
            source, _ = resolve_wire_pair(
                self.common_wire_pair, port.source_name, port.destination_name
            )
            return port.wire_direction, source

        for tile in [
            *self.tile_dic.values(),
            *(t for row in self.tile for t in row if t is not None),
            *(t for st in self.super_tile_dic.values() for t in st.tiles),
        ]:
            tile.ports_info = sorted(tile.ports_info, key=channel_key)

        for y, row in enumerate(self.tile):
            for x, tile in enumerate(row):
                if tile is None:
                    continue
                for port in tile.ports_info:
                    if (
                        abs(port.x_offset) <= 1
                        and abs(port.y_offset) <= 1
                        and port.source_name != NULL_PORT_NAME
                        and port.destination_name != NULL_PORT_NAME
                    ):
                        for i in range(port.wire_count):
                            tile.wire_list.append(
                                Wire(
                                    direction=port.wire_direction,
                                    source=f"{port.source_name}{i}",
                                    x_offset=port.x_offset,
                                    y_offset=port.y_offset,
                                    destination=f"{port.destination_name}{i}",
                                    source_tile="",
                                    destination_tile="",
                                )
                            )
                    elif NULL_PORT_NAME not in (
                        port.source_name,
                        port.destination_name,
                    ):
                        # clamp the x_offset to 1 or -1
                        value = min(max(port.x_offset, -1), 1)
                        cascaded_i = 0
                        for i in range(port.wire_count * abs(port.x_offset)):
                            if i < port.wire_count:
                                cascaded_i = i + port.wire_count * (
                                    abs(port.x_offset) - 1
                                )
                            else:
                                cascaded_i = i - port.wire_count
                                tile.wire_list.append(
                                    Wire(
                                        direction=Direction.JUMP,
                                        source=f"{port.destination_name}{i}",
                                        x_offset=0,
                                        y_offset=0,
                                        destination=f"{port.source_name}{i}",
                                        source_tile=f"X{x}Y{y}",
                                        destination_tile=f"X{x}Y{y}",
                                    )
                                )
                            tile.wire_list.append(
                                Wire(
                                    direction=port.wire_direction,
                                    source=f"{port.source_name}{i}",
                                    x_offset=value,
                                    y_offset=port.y_offset,
                                    destination=f"{port.destination_name}{cascaded_i}",
                                    source_tile=f"X{x}Y{y}",
                                    destination_tile=(
                                        f"X{x + value}Y{y + port.y_offset}"
                                    ),
                                )
                            )

                        # clamp the y_offset to 1 or -1
                        value = min(max(port.y_offset, -1), 1)
                        cascaded_i = 0
                        for i in range(port.wire_count * abs(port.y_offset)):
                            if i < port.wire_count:
                                cascaded_i = i + port.wire_count * (
                                    abs(port.y_offset) - 1
                                )
                            else:
                                cascaded_i = i - port.wire_count
                                tile.wire_list.append(
                                    Wire(
                                        direction=Direction.JUMP,
                                        source=f"{port.destination_name}{i}",
                                        x_offset=0,
                                        y_offset=0,
                                        destination=f"{port.source_name}{i}",
                                        source_tile=f"X{x}Y{y}",
                                        destination_tile=f"X{x}Y{y}",
                                    )
                                )
                            tile.wire_list.append(
                                Wire(
                                    direction=port.wire_direction,
                                    source=f"{port.source_name}{i}",
                                    x_offset=port.x_offset,
                                    y_offset=value,
                                    destination=f"{port.destination_name}{cascaded_i}",
                                    source_tile=f"X{x}Y{y}",
                                    destination_tile=(
                                        f"X{x + port.x_offset}Y{y + value}"
                                    ),
                                )
                            )
                    elif (
                        port.source_name != NULL_PORT_NAME
                        and port.destination_name == NULL_PORT_NAME
                    ):
                        source_name, dest_name = resolve_wire_pair(
                            self.common_wire_pair,
                            port.source_name,
                            port.destination_name,
                        )

                        value = min(max(port.x_offset, -1), 1)
                        for i in range(port.wire_count * abs(port.x_offset)):
                            tile.wire_list.append(
                                Wire(
                                    direction=port.wire_direction,
                                    source=f"{source_name}{i}",
                                    x_offset=value,
                                    y_offset=port.y_offset,
                                    destination=f"{dest_name}{i}",
                                    source_tile=f"X{x}Y{y}",
                                    destination_tile=(
                                        f"X{x + value}Y{y + port.y_offset}"
                                    ),
                                )
                            )

                        value = min(max(port.y_offset, -1), 1)
                        for i in range(port.wire_count * abs(port.y_offset)):
                            tile.wire_list.append(
                                Wire(
                                    direction=port.wire_direction,
                                    source=f"{source_name}{i}",
                                    x_offset=port.x_offset,
                                    y_offset=value,
                                    destination=f"{dest_name}{i}",
                                    source_tile=f"X{x}Y{y}",
                                    destination_tile=(
                                        f"X{x + port.x_offset}Y{y + value}"
                                    ),
                                )
                            )
                tile.wire_list = list(dict.fromkeys(tile.wire_list))

        # SJUMP wire pass: for every supertile placement, add SJUMP wires from the
        # child tiles to the master tile (forward) and back (reverse).
        touched: set[tuple[int, int]] = set()
        for base_fx, base_fy, super_tile in self.iter_super_tile_placements():
            tx_local, ty_local = super_tile.get_master_tile_coords()
            ftx = base_fx + tx_local
            fty = base_fy + ty_local
            master_tile = self.tile[fty][ftx]
            if master_tile is None:
                raise InvalidState(
                    f"Supertile {super_tile.name} placed at X{base_fx}Y{base_fy} has "
                    f"its master tile at X{ftx}Y{fty}, but that fabric cell is NULL."
                )

            for ly, st_row in enumerate(super_tile.tile_map):
                for lx, st_tile in enumerate(st_row):
                    if st_tile is None:
                        continue
                    fy = base_fy + ly
                    fx = base_fx + lx
                    grid_tile = self.tile[fy][fx]
                    if grid_tile is None:
                        raise InvalidState(
                            f"Supertile {super_tile.name} placed at "
                            f"X{base_fx}Y{base_fy} expects {st_tile.name} at "
                            f"X{fx}Y{fy}, but that fabric cell is NULL."
                        )

                    for p in grid_tile.get_sjump_ports():
                        if not p.is_output:
                            continue
                        for i in range(p.wire_count):
                            grid_tile.wire_list.append(
                                Wire(
                                    direction=Direction.SJUMP,
                                    source=f"{p.name}{i}",
                                    x_offset=ftx - fx,
                                    y_offset=fty - fy,
                                    destination=f"{st_tile.name}_{p.name}{i}",
                                    source_tile=f"X{fx}Y{fy}",
                                    destination_tile=f"X{ftx}Y{fty}",
                                )
                            )

                    # Reverse: supertile SM output ({child_name}_{port}) back down to
                    # the child tile's INPUT port. The source lives in the wrapper at
                    # the master tile, so the wire is owned by the master.
                    for p in grid_tile.get_sjump_ports():
                        if not p.is_input:
                            continue
                        for i in range(p.wire_count):
                            master_tile.wire_list.append(
                                Wire(
                                    direction=Direction.SJUMP,
                                    source=f"{st_tile.name}_{p.name}{i}",
                                    x_offset=fx - ftx,
                                    y_offset=fy - fty,
                                    destination=f"{p.name}{i}",
                                    source_tile=f"X{ftx}Y{fty}",
                                    destination_tile=f"X{fx}Y{fy}",
                                )
                            )
                    touched.add((fx, fy))
                    touched.add((ftx, fty))

        for fx, fy in touched:
            tile = self.tile[fy][fx]
            if tile is None:
                raise InvalidState(
                    f"Fabric cell X{fx}Y{fy} got SJUMP wires but is NULL."
                )
            tile.wire_list = list(dict.fromkeys(tile.wire_list))

    @property
    def has_timing(self) -> bool:
        """Whether `set_timing` ran on the fabric.

        Returns
        -------
        bool
            True once the fabric holds placeholder or characterised timing.
        """
        return self.clock_arrival is not None

    def get_clock_arrival(self) -> Ns:
        """Return the clock arrival at every flop of the fabric.

        Returns
        -------
        Ns
            The clock arrival.

        Raises
        ------
        ValueError
            If no timing is set on the fabric.
        """
        if self.clock_arrival is None:
            raise ValueError(f"Fabric {self.name!r} has no clock arrival.")
        return self.clock_arrival

    def tile_copies(self) -> Iterator[Tile]:
        """Yield every copy of every tile type.

        The parser deep-copies a tile type into each grid placement and each
        supertile member cell, so data of a tile type is written to all of them.

        Yields
        ------
        Tile
            Each tile type, then each grid placement, then each supertile member.
        """
        yield from self.tile_dic.values()
        for _, tile in self:
            if tile is not None:
                yield tile
        for super_tile in self.super_tile_dic.values():
            for row in super_tile.tile_map:
                yield from (tile for tile in row if tile is not None)

    def pips_by_tile_type(self) -> dict[str, list[Pip]]:
        """Return the switch pips and the wire pips of every tile type.

        Copies of one tile type differ in their SJUMP wires, so the wire pips of
        a type are those of all its copies.

        Returns
        -------
        dict[str, list[Pip]]
            By tile type name: its switch pips, then each distinct wire pip.
        """
        pips: dict[str, dict[Pip, None]] = {
            name: dict.fromkeys(tile.switch_matrix.pips())
            for name, tile in self.tile_dic.items()
        }
        for tile in self.tile_copies():
            pips[tile.name].update(dict.fromkeys(wire.pip for wire in tile.wire_list))
        return {name: list(type_pips) for name, type_pips in pips.items()}

    def set_timing(
        self,
        *,
        tile_arcs: Mapping[str, Sequence[BelArcs]],
        tile_pip_delays: Mapping[str, Mapping[Pip, Ns]],
        super_tile_arcs: Mapping[str, Sequence[BelArcs]],
        super_tile_pip_delays: Mapping[str, Mapping[SwitchPip, Ns]],
        clock_arrival: Ns,
    ) -> None:
        """Set the timing of every tile and supertile type on all its copies.

        Copies of a type share the arcs and the switch-matrix delays given for
        it, so an arc names the ports of the BEL of the tile type.

        Parameters
        ----------
        tile_arcs : Mapping[str, Sequence[BelArcs]]
            By tile type name: the arcs of its BELs, in `Tile.bels` order.
        tile_pip_delays : Mapping[str, Mapping[Pip, Ns]]
            By tile type name: the delay of every pip of `pips_by_tile_type`.
        super_tile_arcs : Mapping[str, Sequence[BelArcs]]
            By supertile type name: the arcs of its BELs, in `SuperTile.bels`
            order.
        super_tile_pip_delays : Mapping[str, Mapping[SwitchPip, Ns]]
            By name of each supertile type with a switch matrix: the delay of
            every pip of that matrix.
        clock_arrival : Ns
            Clock arrival at every flop.
        """
        switch_delays = {
            name: {pip: tile_pip_delays[name][pip] for pip in tile.switch_matrix.pips()}
            for name, tile in self.tile_dic.items()
        }
        for tile in self.tile_copies():
            tile.switch_matrix = replace(
                tile.switch_matrix, pip_delays=switch_delays[tile.name]
            )
            tile.wire_list = [
                replace(wire, delay=tile_pip_delays[tile.name][wire.pip])
                for wire in tile.wire_list
            ]
            for bel, arcs in zip(tile.bels, tile_arcs[tile.name], strict=True):
                bel.arcs = arcs
        for name, super_tile in self.super_tile_dic.items():
            if super_tile.switch_matrix is not None:
                super_tile.switch_matrix = replace(
                    super_tile.switch_matrix, pip_delays=super_tile_pip_delays[name]
                )
            for bel, arcs in zip(super_tile.bels, super_tile_arcs[name], strict=True):
                bel.arcs = arcs
        self.clock_arrival = clock_arrival

    def placed_tile_bels(self, x: int, y: int) -> list[PlacedBel]:
        """Return the BELs of the grid tile at `(x, y)` at their places.

        Parameters
        ----------
        x : int
            Tile X coordinate.
        y : int
            Tile Y coordinate.

        Returns
        -------
        list[PlacedBel]
            The tile's own BELs, Z 0 onwards in `Tile.bels` order.

        Raises
        ------
        ValueError
            If the grid holds no tile at `(x, y)`.
        """
        tile = self.tile[y][x]
        if tile is None:
            raise ValueError(f"The fabric grid holds no tile at X{x}Y{y}.")
        return [PlacedBel(bel, x, y, z) for z, bel in enumerate(tile.bels)]

    def super_tile_placements(
        self, super_tile: SuperTile | None = None
    ) -> list[SuperTilePlacement]:
        """Return every supertile placement with its BELs at their places.

        A supertile's BELs sit in its master tile after that tile's own BELs and
        after the BELs of every supertile placed on it earlier, in
        `iter_super_tile_placements` order. Two supertiles anchored on one master
        tile therefore never share a Z position.

        Parameters
        ----------
        super_tile : SuperTile | None
            If given, only the placements of this supertile are returned. Their
            Z positions still count every supertile placed before them.

        Returns
        -------
        list[SuperTilePlacement]
            The placements, in `iter_super_tile_placements` order.

        Raises
        ------
        ValueError
            If the master tile of a placement is not in the fabric grid.
        """
        next_z: dict[tuple[int, int], int] = {}
        placements = []
        for base_x, base_y, placed in self.iter_super_tile_placements():
            local_x, local_y = placed.get_master_tile_coords()
            x, y = base_x + local_x, base_y + local_y
            master = self.tile[y][x]
            if master is None:
                raise ValueError(
                    f"SuperTile {placed.name} is placed at X{x}Y{y}, "
                    "but the fabric grid holds no tile there."
                )
            first_z = next_z.get((x, y), len(master.bels))
            bels = [
                PlacedBel(bel, x, y, first_z + i) for i, bel in enumerate(placed.bels)
            ]
            next_z[(x, y)] = first_z + len(bels)
            if super_tile is None or placed is super_tile:
                placements.append(SuperTilePlacement(placed, master, x, y, bels))
        return placements

    def iter_super_tile_placements(
        self, super_tile: SuperTile | None = None
    ) -> Generator[tuple[int, int, SuperTile], None, None]:
        """Yield `(base_fx, base_fy, super_tile)` for every supertile placement.

        Each supertile type's `tile_map` pattern is matched against the fabric
        grid; `(base_fx, base_fy)` is the top-left corner of a match. Shared by
        the SJUMP wire pass, the nextpnr model, and the bitstream spec so they all
        locate supertile instances identically.

        Parameters
        ----------
        super_tile : SuperTile | None
            If given, only placements of this supertile are yielded; otherwise
            every supertile type in the fabric is scanned.

        Yields
        ------
        tuple[int, int, SuperTile]
            The placement's top-left grid coordinates and the supertile there.
        """
        candidates = (
            [super_tile]
            if super_tile is not None
            else list(self.super_tile_dic.values())
        )
        for st in candidates:
            for base_fy in range(len(self.tile) - st.max_height + 1):
                for base_fx in range(len(self.tile[base_fy]) - st.max_width + 1):
                    if self._matches_super_tile(st, base_fx, base_fy):
                        yield base_fx, base_fy, st

    def _matches_super_tile(
        self, super_tile: SuperTile, base_fx: int, base_fy: int
    ) -> bool:
        """Return whether `super_tile`'s tile_map matches the grid at the base."""
        for ly, st_row in enumerate(super_tile.tile_map):
            for lx, st_tile in enumerate(st_row):
                fy = base_fy + ly
                fx = base_fx + lx
                grid_tile = self.tile[fy][fx]
                if st_tile is None:
                    if grid_tile is not None:
                        return False
                elif grid_tile is None or grid_tile.name != st_tile.name:
                    return False
        return True

    def __repr__(self) -> str:
        """Return the string representation of the fabric.

        Returns
        -------
        str
            A formatted string showing the fabric layout and key parameters.
        """
        fabric = ""
        for i in range(self.number_of_rows):
            for j in range(self.number_of_columns):
                grid_tile = self.tile[i][j]
                if grid_tile is None:
                    fabric += "Null".ljust(15) + "\t"
                else:
                    fabric += f"{str(grid_tile.name).ljust(15)}\t"
            fabric += "\n"

        fabric += "\n"
        fabric += f"number_of_columns: {self.number_of_columns}\n"
        fabric += f"number_of_rows: {self.number_of_rows}\n"
        fabric += f"config_bit_mode: {self.config_bit_mode}\n"
        fabric += f"frame_bits_per_row: {self.frame_bits_per_row}\n"
        fabric += f"max_frames_per_col: {self.max_frames_per_col}\n"
        fabric += f"package: {self.package}\n"
        fabric += (
            f"generate_delay_in_switch_matrix: {self.generate_delay_in_switch_matrix}\n"
        )
        fabric += f"multiplexer_style: {self.multiplexer_style}\n"
        fabric += f"super_tile_enable: {self.super_tile_enable}\n"
        fabric += f"disable_user_clk: {self.disable_user_clk}\n"
        fabric += f"user_clk_side: {self.user_clk_side}\n"
        fabric += f"multi_clk_domains: {self.multi_clk_domains}\n"
        fabric += f"tile_dic: {list(self.tile_dic.keys())}\n"
        return fabric

    def __iter__(self) -> Generator[tuple[tuple[int, int], Tile | None]]:
        """Iterate over all tiles in the fabric in row-major order.

        Yields
        ------
        tuple[tuple[int, int], Tile | None]
            A tuple where the first element is the (x, y) coordinates and the
            second is the Tile at that position or None if the position is
            empty.
        """
        for y, row in enumerate(self.tile):
            for x, tile in enumerate(row):
                yield (x, y), tile

    def get_tile_by_name(self, name: str) -> Tile | SuperTile:
        """Get a tile or supertile by its name from the fabric.

        Searches the used tiles, then the unused tiles, then the supertiles.
        Callers that can only handle an ordinary tile must narrow the result.

        Parameters
        ----------
        name : str
            The name of the tile or supertile to retrieve.

        Returns
        -------
        Tile | SuperTile
            The tile or supertile object.

        Raises
        ------
        KeyError
            If `name` is neither a tile nor a supertile.
        """
        ret = self.tile_dic.get(name)
        if ret is None:
            ret = self.unused_tile_dic.get(name)
        if ret is not None:
            return ret

        # `get_super_tile_by_name` reports a missing supertile, which is the wrong
        # name for what the caller asked about.
        try:
            return self.get_super_tile_by_name(name)
        except KeyError:
            raise KeyError(f"Tile {name} not found in fabric.") from None

    def get_super_tile_by_name(self, name: str) -> SuperTile:
        """Get a supertile by its name from the fabric.

        Searches for the supertile first in the used supertiles dictionary, then in the
        unused supertiles dictionary if not found.

        Parameters
        ----------
        name : str
            The name of the supertile to retrieve.

        Returns
        -------
        SuperTile
            The super tile object if found.

        Raises
        ------
        KeyError
            If the super tile name is not found in either used or unused super tiles.
        """
        ret = self.super_tile_dic.get(name)
        if ret is None:
            ret = self.unused_super_tile_dic.get(name)
        if ret is None:
            raise KeyError(f"SuperTile {name} not found in fabric.")

        return ret

    def get_all_unique_bels(self) -> list[Bel]:
        """Get all unique BELs from all tiles and supertiles in the fabric.

        Returns
        -------
        list[Bel]
            A list of all unique BELs across all tiles and supertiles.
        """
        bels = list()
        for tile in self.tile_dic.values():
            bels.extend(tile.bels)
        for super_tile in self.super_tile_dic.values():
            bels.extend(super_tile.bels)
        return bels

    def get_bels_by_tile_xy(self, x: int, y: int) -> list[Bel]:
        """Get all the Bels of a tile.

        Parameters
        ----------
        x : int
            The x coordinate of / column the tile.
        y : int
            The y coordinate / row of the tile.

        Returns
        -------
        list[Bel]
            A list of Bels in the tile.

        Raises
        ------
        ValueError
            Tile coordinates are out of range.
        """
        if x < 0 or x >= self.number_of_columns or y < 0 or y >= self.number_of_rows:
            raise ValueError(
                f"Invalid tile coordinates: ({x},{y}) max (0,0) - "
                f"({self.number_of_rows},{self.number_of_columns})"
            )
        grid_tile = self.tile[y][x]
        if grid_tile is None:
            return []

        return grid_tile.bels

    def find_tile_positions(self, tile: Tile | SuperTile) -> list[tuple[int, int]]:
        """Find all positions where a tile or supertile appears in the fabric grid.

        Parameters
        ----------
        tile : Tile | SuperTile
            The tile or supertile to search for

        Returns
        -------
        list[tuple[int, int]]
            List of (x, y) positions where the tile/supertile appears, empty if
            not found
        """
        positions = []
        if isinstance(tile, SuperTile):
            # For SuperTiles, find where they appear
            for y, row in enumerate(self.tile):
                for x, fabric_tile in enumerate(row):
                    if fabric_tile is None:
                        continue
                    # Check if this fabric tile belongs to the supertile
                    for st in self.super_tile_dic.values():
                        if st == tile:
                            # Check if fabric_tile is part of this supertile
                            for st_row in st.tile_map:
                                for st_tile in st_row:
                                    if st_tile and st_tile.name == fabric_tile.name:
                                        positions.append((x, y))
        else:
            # For regular Tiles, find where they appear
            for y, row in enumerate(self.tile):
                for x, fabric_tile in enumerate(row):
                    if fabric_tile and fabric_tile.name == tile.name:
                        positions.append((x, y))

        return positions

    def determine_border_side(self, x: int, y: int) -> Side | None:
        """Determine which border side a tile position is on, if any.

        Parameters
        ----------
        x : int
            X coordinate in the fabric grid
        y : int
            Y coordinate in the fabric grid

        Returns
        -------
        Side | None
            The border side (NORTH, SOUTH, EAST, or WEST) if the position is on
            a border, None otherwise. If on a corner, returns the vertical side
            (NORTH or SOUTH) as priority.
        """
        is_north = y == 0
        is_south = y == self.number_of_rows - 1
        is_east = x == self.number_of_columns - 1
        is_west = x == 0

        # Priority: corners get vertical sides (NORTH/SOUTH)
        if is_north:
            return Side.NORTH
        if is_south:
            return Side.SOUTH
        if is_east:
            return Side.EAST
        if is_west:
            return Side.WEST

        return None

    def get_all_unique_tiles(self) -> list[Tile | SuperTile]:
        """Get list of unique tile types used in the fabric.

        Returns
        -------
        list[Tile | SuperTile]
            List of unique tile types (one instance per type name)
        """
        result: list[Tile | SuperTile] = []

        # Add all regular tiles from tile_dic
        result.extend([i for i in self.tile_dic.values() if not i.part_of_super_tile])

        result.extend(self.super_tile_dic.values())

        return result

    def get_super_tile_containing(self, tile_name: str) -> SuperTile | None:
        """Return the SuperTile that contains the named tile, if any.

        Parameters
        ----------
        tile_name : str
            Name of the (sub-)tile to look up.

        Returns
        -------
        SuperTile | None
            The SuperTile whose constituent tiles include ``tile_name``, or None
            if the tile is not part of any SuperTile.
        """
        for super_tile in self.super_tile_dic.values():
            if any(tile.name == tile_name for tile in super_tile.tiles):
                return super_tile
        return None

    def get_tile_row_column_indices(self, tile_name: str) -> tuple[set[int], set[int]]:
        """Get all row and column indices where a tile type appears.

        Parameters
        ----------
        tile_name : str
            Name of the tile type to search for

        Returns
        -------
        tuple[set[int], set[int]]
            (row_indices, column_indices) where the tile type appears
        """
        rows: set[int] = set()
        cols: set[int] = set()

        for row_idx, row in enumerate(self.tile):
            for col_idx, tile in enumerate(row):
                if tile is not None and tile.name == tile_name:
                    rows.add(row_idx)
                    cols.add(col_idx)

        return rows, cols
