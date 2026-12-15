"""Tile class definition for FPGA fabric representation."""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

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
from fabulous.fabric_definition.gen_io import GenIO
from fabulous.fabric_definition.port import TilePort
from fabulous.fabric_definition.switch_matrix import SwitchMatrix
from fabulous.fabric_definition.wire import Wire


def _min_die_area(
    tiles: Sequence["Tile"],
    x_pitch: Decimal,
    y_pitch: Decimal,
    x_pin_thickness_mult: Decimal,
    y_pin_thickness_mult: Decimal,
    edge_offset: int,
    frame_strobe_width: int = 0,
    frame_data_width: int = 0,
) -> tuple[Decimal, Decimal]:
    """Compute minimum `(width, height)` from pin counts across `tiles`."""
    x_io = max(
        (t.get_port_count(s) for t in tiles for s in (Side.NORTH, Side.SOUTH)),
        default=0,
    )
    y_io = max(
        (t.get_port_count(s) for t in tiles for s in (Side.WEST, Side.EAST)),
        default=0,
    )
    return (
        (Decimal(x_io + frame_strobe_width) * x_pin_thickness_mult + edge_offset)
        * x_pitch,
        (Decimal(y_io + frame_data_width) * y_pin_thickness_mult + edge_offset)
        * y_pitch,
    )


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
    gen_ios : list[GenIO]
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
    gen_ios : list[GenIO]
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
    gen_ios: list[GenIO]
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
        gen_ios: list[GenIO],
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
            pin_order_config = {
                side: PinOrderConfig(sort_mode=PinSortMode.BUS_MAJOR)
                for side in (Side.NORTH, Side.EAST, Side.SOUTH, Side.WEST)
            }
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
        return isinstance(__o, Tile) and self.name == __o.name

    def get_side_ports(self, side: Side) -> list[TilePort]:
        """Return non-NULL ports on the selected edge of the tile."""
        return [
            port
            for port in self.ports_info
            if port.side_of_tile == side and not port.name_is_null
        ]

    def _ports_in_direction(
        self, direction: Direction, io: IO | None
    ) -> list[TilePort]:
        """Return non-NULL ports with the given wire direction and optional IO."""
        return [
            port
            for port in self.ports_info
            if port.wire_direction == direction
            and not port.name_is_null
            and (direction is Direction.SJUMP or port.io_direction == io)
        ]

    def get_west_side_ports(self) -> list[TilePort]:
        """Return non-NULL ports on the west edge of the tile."""
        return self.get_side_ports(Side.WEST)

    def get_east_side_ports(self) -> list[TilePort]:
        """Return non-NULL ports on the east edge of the tile."""
        return self.get_side_ports(Side.EAST)

    def get_north_side_ports(self) -> list[TilePort]:
        """Return non-NULL ports on the north edge of the tile."""
        return self.get_side_ports(Side.NORTH)

    def get_south_side_ports(self) -> list[TilePort]:
        """Return non-NULL ports on the south edge of the tile."""
        return self.get_side_ports(Side.SOUTH)

    def get_north_ports(self, io: IO) -> list[TilePort]:
        """Return non-NULL northbound ports of the selected I/O direction."""
        return self._ports_in_direction(Direction.NORTH, io)

    def get_south_ports(self, io: IO) -> list[TilePort]:
        """Return non-NULL southbound ports of the selected I/O direction."""
        return self._ports_in_direction(Direction.SOUTH, io)

    def get_east_ports(self, io: IO) -> list[TilePort]:
        """Return non-NULL eastbound ports of the selected I/O direction."""
        return self._ports_in_direction(Direction.EAST, io)

    def get_west_ports(self, io: IO) -> list[TilePort]:
        """Return non-NULL westbound ports of the selected I/O direction."""
        return self._ports_in_direction(Direction.WEST, io)

    def get_sjump_ports(self) -> list[TilePort]:
        """Return non-NULL SJUMP ports between this tile and its supertile."""
        return self._ports_in_direction(Direction.SJUMP, None)

    def iter_routing_ports(self, io: IO | None = None) -> Iterator[TilePort]:
        """Yield intertile channel ports in declaration order."""
        for port in self.ports_info:
            if port.wire_direction not in (Direction.JUMP, Direction.SJUMP) and (
                io is None or port.io_direction == io
            ):
                yield port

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
            for p in self.iter_routing_ports(IO.OUTPUT)
            if p.source_name != "NULL"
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
        return self.switch_matrix.no_config_bits + sum(
            bel.config_bit for bel in self.bels
        )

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
        for port in self.get_side_ports(side):
            inputs, outputs = port.expand_port_info(ExpandMode.ALL)
            if port.name == port.source_name:
                total += len(inputs)
            elif port.name == port.destination_name:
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
        return _min_die_area(
            (self,),
            x_pitch,
            y_pitch,
            x_pin_thickness_mult,
            y_pin_thickness_mult,
            edge_offset,
            frame_strobe_width,
            frame_data_width,
        )
