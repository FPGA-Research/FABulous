"""Tile class definition for FPGA fabric representation."""

from copy import copy
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Self

from fabulous.fabric_definition.bel import Bel
from fabulous.fabric_definition.configmem import ConfigMem
from fabulous.fabric_definition.define import (
    IO,
    Direction,
    ExpandMode,
    PinOrderConfig,
    PinSortMode,
    Side,
)
from fabulous.fabric_definition.gen_io import Gen_IO
from fabulous.fabric_definition.port import TilePort
from fabulous.fabric_definition.switch_matrix import SwitchMatrix
from fabulous.fabric_definition.wire import Wire


def tile_directory(name: str, tile_dir: Path, matrix_file: Path) -> Path:
    """Return the directory a tile's own files are written to and read from.

    A tile declared inside `fabric.csv` has no CSV of its own, so its switch
    matrix's directory is used. A free function because the parser needs it
    before the `Tile` exists.

    Parameters
    ----------
    name : str
        The tile's name.
    tile_dir : Path
        The CSV the tile is defined in, which `Tile.tile_dir` holds.
    matrix_file : Path
        The tile's switch matrix file.

    Returns
    -------
    Path
        The tile's directory, which a `CONFIGMEM` or `MATRIX` entry does not
        move.
    """
    if tile_dir.stem == name:
        return tile_dir.parent
    return matrix_file.parent


@dataclass
class Tile:
    """Store information about a tile.

    Parameters
    ----------
    name : str
        The name of the tile
    ports : list[TilePort]
        List of ports for the tile
    bels : list[Bel]
        List of Basic Elements of Logic (BELs) in the tile
    tile_dir : Path
        Directory path for the tile
    switch_matrix : SwitchMatrix
        Switch matrix of the tile, holding its source file, connectivity, and
        config-bit count.
    config_mem : ConfigMem
        The tile's configuration memory. It holds no bits until a mapping is
        read or generated, and never does on a FLIPFLOP_CHAIN fabric.
    gen_ios : list[Gen_IO]
        List of general I/O components
    user_clk : bool
        True if the tile uses a clk signal
    pin_order_config : dict[Side, PinOrderConfig] | None
        Configuration for pin ordering on each side of the tile. If None, defaults to
        BUS_MAJOR sorting on all sides.

    Attributes
    ----------
    name : str
        The name of the tile
    ports_info : list[TilePort]
        The list of ports of the tile
    bels: list[Bel]
        The list of BELs of the tile
    switch_matrix : SwitchMatrix
        The switch matrix of the tile
    config_mem : ConfigMem
        The tile's configuration memory
    gen_ios : list[Gen_IO]
        The list of GEN_IOs of the tile
    with_user_clk : bool
        Whether the tile has a user_clk port. Default is False.
    wire_list : list[Wire]
        The list of wires of the tile
    tile_dir : Path
        The path to the tile folder
    part_of_super_tile : bool
        Whether the tile is part of a super tile. Default is False.
    pin_order_config : dict
        Configuration for pin ordering on each side of the tile.
    """

    name: str
    ports_info: list[TilePort]
    bels: list[Bel]
    switch_matrix: SwitchMatrix
    config_mem: ConfigMem
    gen_ios: list[Gen_IO]
    with_user_clk: bool = False
    wire_list: list[Wire] = field(default_factory=list)
    tile_dir: Path = Path()
    part_of_super_tile: bool = False
    pin_order_config: dict = field(default_factory=dict)

    def __init__(
        self,
        name: str,
        ports: list[TilePort],
        bels: list[Bel],
        tile_dir: Path,
        switch_matrix: SwitchMatrix,
        config_mem: ConfigMem,
        gen_ios: list[Gen_IO],
        user_clk: bool,
        pin_order_config: dict[Side, PinOrderConfig] | None = None,
    ) -> None:
        self.name = name
        self.ports_info = ports
        self.bels = bels
        self.gen_ios = gen_ios
        self.switch_matrix = switch_matrix
        self.with_user_clk = user_clk
        self.wire_list = []
        self.tile_dir = tile_dir
        self.config_mem = config_mem

        if pin_order_config is None:
            self.pin_order_config = {
                Side.NORTH: PinOrderConfig(sort_mode=PinSortMode.BUS_MAJOR),
                Side.EAST: PinOrderConfig(sort_mode=PinSortMode.BUS_MAJOR),
                Side.SOUTH: PinOrderConfig(sort_mode=PinSortMode.BUS_MAJOR),
                Side.WEST: PinOrderConfig(sort_mode=PinSortMode.BUS_MAJOR),
            }
        else:
            self.pin_order_config = pin_order_config

    def __eq__(self, __o: object, /) -> bool:
        """Check equality between tiles based on their name.

        Parameters
        ----------
        __o : object
            The object to compare with.

        Returns
        -------
        bool
            True if both tiles have the same name, False otherwise.
        """
        if __o is None or not isinstance(__o, Tile):
            return False
        return self.name == __o.name

    def copy_for_placement(self) -> Self:
        """Return a placement copy sharing immutable tile metadata.

        Grid cells need their own `wire_list` and top-level containers, while
        `switch_matrix`, `bels`, `gen_ios`, `ports_info` entries, and
        `config_mem` are read-only tile definitions shared across placements.

        Returns
        -------
        Self
            A `Tile` copy ready to be placed in the fabric grid.
        """
        tile_copy = copy(self)
        tile_copy.ports_info = list(self.ports_info)
        tile_copy.wire_list = []
        tile_copy.pin_order_config = dict(self.pin_order_config)
        return tile_copy

    def get_west_side_ports(self) -> list[TilePort]:
        """Get all ports physically located on the west side of the tile.

        Returns
        -------
        list[TilePort]
            List of ports on the west side, excluding NULL ports.
        """
        return [
            p
            for p in self.ports_info
            if p.side_of_tile == Side.WEST and not p.name_is_null
        ]

    def get_east_side_ports(self) -> list[TilePort]:
        """Get all ports physically located on the east side of the tile.

        Returns
        -------
        list[TilePort]
            List of ports on the east side, excluding NULL ports.
        """
        return [
            p
            for p in self.ports_info
            if p.side_of_tile == Side.EAST and not p.name_is_null
        ]

    def get_north_side_ports(self) -> list[TilePort]:
        """Get all ports physically located on the north side of the tile.

        Returns
        -------
        list[TilePort]
            List of ports on the north side, excluding NULL ports.
        """
        return [
            p
            for p in self.ports_info
            if p.side_of_tile == Side.NORTH and not p.name_is_null
        ]

    def get_south_side_ports(self) -> list[TilePort]:
        """Get all ports physically located on the south side of the tile.

        Returns
        -------
        list[TilePort]
            List of ports on the south side, excluding NULL ports.
        """
        return [
            p
            for p in self.ports_info
            if p.side_of_tile == Side.SOUTH and not p.name_is_null
        ]

    def get_north_ports(self, io: IO) -> list[TilePort]:
        """Get all ports with north wire direction filtered by I/O type.

        Parameters
        ----------
        io : IO
            The I/O direction to filter by (INPUT or OUTPUT).

        Returns
        -------
        list[TilePort]
            List of north-direction ports with specified I/O type, excluding NULL ports.
        """
        return [
            p
            for p in self.ports_info
            if p.wire_direction == Direction.NORTH
            and not p.name_is_null
            and p.io_direction == io
        ]

    def get_south_ports(self, io: IO) -> list[TilePort]:
        """Get all ports with south wire direction filtered by I/O type.

        Parameters
        ----------
        io : IO
            The I/O direction to filter by (INPUT or OUTPUT).

        Returns
        -------
        list[TilePort]
            List of south-direction ports with specified I/O type, excluding NULL ports.
        """
        return [
            p
            for p in self.ports_info
            if p.wire_direction == Direction.SOUTH
            and not p.name_is_null
            and p.io_direction == io
        ]

    def get_east_ports(self, io: IO) -> list[TilePort]:
        """Get all ports with east wire direction filtered by I/O type.

        Parameters
        ----------
        io : IO
            The I/O direction to filter by (INPUT or OUTPUT).

        Returns
        -------
        list[TilePort]
            List of east-direction ports with specified I/O type, excluding NULL ports.
        """
        return [
            p
            for p in self.ports_info
            if p.wire_direction == Direction.EAST
            and not p.name_is_null
            and p.io_direction == io
        ]

    def get_west_ports(self, io: IO) -> list[TilePort]:
        """Get all ports with west wire direction filtered by I/O type.

        Parameters
        ----------
        io : IO
            The I/O direction to filter by (INPUT or OUTPUT).

        Returns
        -------
        list[TilePort]
            List of west-direction ports with specified I/O type, excluding NULL ports.
        """
        return [
            p
            for p in self.ports_info
            if p.wire_direction == Direction.WEST
            and not p.name_is_null
            and p.io_direction == io
        ]

    def get_sjump_ports(self) -> list[TilePort]:
        """Get all ports with SJUMP wire direction.

        SJUMP ports are one-way connections between the tile and a supertile
        BEL: OUTPUT ports exit toward the supertile switch matrix, INPUT ports
        receive results back. Both directions are returned; callers filter by
        `in_out` as needed.

        Returns
        -------
        list[TilePort]
            List of SJUMP-direction ports, excluding NULL ports.
        """
        return [
            p
            for p in self.ports_info
            if p.wire_direction == Direction.SJUMP and not p.name_is_null
        ]

    def get_tile_input_names(self) -> list[str]:
        """Get all input port destination names for the tile.

        Returns
        -------
        list[str]
            List of destination names for input ports, excluding NULL, JUMP,
            and SJUMP direction ports.
        """
        return [
            p.destination_name
            for p in self.ports_info
            if p.destination_name != "NULL"
            and p.wire_direction not in (Direction.JUMP, Direction.SJUMP)
            and p.is_input
        ]

    def get_tile_output_names(self) -> list[str]:
        """Get all output port source names for the tile.

        Returns
        -------
        list[str]
            List of source names for output ports, excluding NULL, JUMP, and
            SJUMP direction ports.
        """
        return [
            p.source_name
            for p in self.ports_info
            if p.source_name != "NULL"
            and p.wire_direction not in (Direction.JUMP, Direction.SJUMP)
            and p.is_output
        ]

    @property
    def directory(self) -> Path:
        """The directory the tile's own files are written to and read from.

        Returns
        -------
        Path
            What `tile_directory` returns for this tile.
        """
        return tile_directory(self.name, self.tile_dir, self.switch_matrix.matrix_file)

    @property
    def global_config_bits(self) -> int:
        """Get the total number of global configuration bits.

        Calculates the sum of switch matrix configuration bits
        and all BEL configuration bits.

        Returns
        -------
        int
            Total number of global configuration bits for the tile.
        """
        ret = self.switch_matrix.no_config_bits

        for b in self.bels:
            ret += b.config_bit

        return ret

    def get_port_count(self, side: Side) -> int:
        """Count total number of expanded physical pins on a given side of the tile.

        Parameters
        ----------
        side : Side
            The side of the tile to count ports for.

        Returns
        -------
        int
            Total number of expanded ports on the given side.
        """
        total = 0
        for p in self.ports_info:
            if p.side_of_tile != side or p.name_is_null:
                continue
            inputs, outputs = p.expand_port_info(ExpandMode.ALL)
            if p.name == p.source_name:
                total += len(inputs)
            elif p.name == p.destination_name:
                total += len(outputs)

        return total

    def get_min_die_area(
        self,
        x_pitch: Decimal,
        y_pitch: Decimal,
        x_pin_thickness_mult: Decimal = Decimal(1),
        y_pin_thickness_mult: Decimal = Decimal(1),
        frame_data_width: int = 32,
        frame_strobe_width: int = 20,
        edge_offset: int = 2,
    ) -> tuple[Decimal, Decimal]:
        """Calculate minimum tile dimensions based on IO pin track requirements.

        The IO pin placer distributes pins across available tracks on each
        tile edge. Each pin occupies `thickness_mult` consecutive tracks,
        and `edge_offset` tracks are reserved at the start of the tile
        (see `tile_io_place.allocate_tracks`).

        The minimum number of tracks on a side is therefore::

            required_tracks = pin_count * thickness_mult + edge_offset

        And the minimum physical dimension is::

            min_dim = required_tracks * pitch

        Parameters
        ----------
        x_pitch : Decimal
            Vertical-layer track pitch (for north/south pins).
        y_pitch : Decimal
            Horizontal-layer track pitch (for east/west pins).
        x_pin_thickness_mult : Decimal
            Number of tracks each north/south pin spans, by default 1.
        y_pin_thickness_mult : Decimal
            Number of tracks each east/west pin spans, by default 1.
        frame_data_width : int
            Frame data width, by default 32.
        frame_strobe_width : int
            Frame strobe width, by default 20.
        edge_offset : int
            Reserved tracks at tile edge, by default 2.

        Returns
        -------
        tuple[Decimal, Decimal]
            (min_width, min_height)
        """
        north_ports = self.get_port_count(Side.NORTH)
        south_ports = self.get_port_count(Side.SOUTH)
        west_ports = self.get_port_count(Side.WEST)
        east_ports = self.get_port_count(Side.EAST)

        x_io_count = Decimal(max(north_ports, south_ports) + frame_strobe_width)
        min_width_io = (x_io_count * x_pin_thickness_mult + edge_offset) * x_pitch

        y_io_count = Decimal(max(west_ports, east_ports) + frame_data_width)
        min_height_io = (y_io_count * y_pin_thickness_mult + edge_offset) * y_pitch

        return min_width_io, min_height_io
