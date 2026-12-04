"""Supertile definition for FPGA fabric.

This module contains the `SuperTile` class, which represents a composite tile made
up of multiple smaller, individual tiles. Supertiles allow for the creation of more
larger, complex and hierarchical structures within the FPGA fabric, combining different
functionalities into a single, reusable block.
"""

from collections.abc import Generator
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from fabulous.fabric_definition.bel import Bel
from fabulous.fabric_definition.configmem import ConfigMem
from fabulous.fabric_definition.define import Origin, Side
from fabulous.fabric_definition.port import TilePort
from fabulous.fabric_definition.switch_matrix import SwitchMatrix
from fabulous.fabric_definition.tile import Tile


def super_tile_directory(name: str, tile_dir: Path, tiles: list[Tile]) -> Path:
    """Return the directory a supertile's wrapper and its child tiles sit in.

    A supertile declared inside `fabric.csv` has no CSV of its own, so its
    directory is the parent of its first child's, where `generateSuperTile`
    expects it. A free function because the parser needs it before the
    `SuperTile` exists.

    Parameters
    ----------
    name : str
        The supertile's name.
    tile_dir : Path
        The CSV the supertile is defined in, which `SuperTile.tileDir` holds.
    tiles : list[Tile]
        The supertile's child tiles.

    Returns
    -------
    Path
        The supertile's directory.
    """
    if tile_dir.stem == name:
        return tile_dir.parent
    return tiles[0].directory.parent


@dataclass
class SuperTile:
    """Store the information about a super tile.

    Attributes
    ----------
    name : str
        The name of the super tile.
    tileDir : Path
        Path to the tile directory.
    tiles : list[Tile]
        The list of tiles that make up the super tile.
    tileMap : list[list[Tile | None]]
        The map of the tiles that make up the super tile. A `None` cell is a
        hole in the supertile's bounding box.
    bels : list[Bel]
        The list of bels of that the super tile contains
    withUserCLK : bool
        Whether the super tile has a userCLK port. Default is False.
    switch_matrix : SwitchMatrix | None
        The supertile switch matrix (source file, connectivity, config bits), or
        None if the supertile has no switch matrix.
    master_tile_coords : tuple[int, int] | None
        Local (x, y) of the master tile, set from the `MASTER` token in the
        supertile CSV. None means no token was given and
        `get_master_tile_coords` derives the master instead. All supertile
        config bits and BELs are anchored to this tile.
    config_mem : ConfigMem
        The supertile's own bits, placed in the crosspoints its master tile
        leaves free.
    origin : Origin
        Which corner of `tileMap` is (0, 0). `Origin.TOP_LEFT` is deprecated
        and removed in 3.0.
    """

    name: str
    tileDir: Path
    tiles: list[Tile]
    tileMap: list[list[Tile | None]]
    bels: list[Bel] = field(default_factory=list)
    withUserCLK: bool = False
    switch_matrix: SwitchMatrix | None = None
    master_tile_coords: tuple[int, int] | None = None
    config_mem: ConfigMem = field(kw_only=True)
    origin: Origin = Origin.TOP_LEFT

    def __post_init__(self) -> None:
        """Reject a `tileMap` with no tile, which has neither anchor nor master.

        Raises
        ------
        ValueError
            If `tileMap` holds no tile.
        """
        if not any(tile is not None for row in self.tileMap for tile in row):
            raise ValueError(f"SuperTile '{self.name}' has no tiles")

    @property
    def north_step(self) -> int:
        """Return the `tileMap` y increment that moves one sub-tile north."""
        return self.origin.north_step

    def tile_at(self, x: int, y: int) -> Tile:
        """Return the sub-tile at local `(x, y)`, which must be occupied.

        `tileMap` has holes for non-rectangular supertiles. Use this where the
        coordinates come from the supertile itself and an empty cell would mean
        the map is inconsistent.

        Parameters
        ----------
        x : int
            Column within the supertile.
        y : int
            Row within the supertile.

        Returns
        -------
        Tile
            The sub-tile at that position.

        Raises
        ------
        ValueError
            If the position holds no tile.
        """
        tile = self.tileMap[y][x]
        if tile is None:
            raise ValueError(f"SuperTile {self.name} has no tile at ({x}, {y}).")
        return tile

    def get_ports_around_tile(self) -> dict[str, list[list[TilePort]]]:
        """Return all the ports that are around the supertile.

        The dictionary key is the location of where the tile is located in the
        supertile map with the format of "X{x}Y{y}",
        where x is the x coordinate of the tile and y is the y coordinate of the tile.
        The tile at `tileMap[0][0]` has key "0,0"; which corner of the
        supertile that is follows `origin`.

        Returns
        -------
        dict[str, list[list[TilePort]]]
            The dictionary of the ports around the super tile.
        """
        ports = {}
        for y, row in enumerate(self.tileMap):
            for x, tile in enumerate(row):
                if tile is None:
                    continue
                ports[f"{x},{y}"] = []
                north, south = y + self.north_step, y - self.north_step
                if not 0 <= north < len(self.tileMap) or self.tileMap[north][x] is None:
                    ports[f"{x},{y}"].append(tile.getNorthSidePorts())
                if x + 1 >= len(self.tileMap[y]) or self.tileMap[y][x + 1] is None:
                    ports[f"{x},{y}"].append(tile.getEastSidePorts())
                if not 0 <= south < len(self.tileMap) or self.tileMap[south][x] is None:
                    ports[f"{x},{y}"].append(tile.getSouthSidePorts())
                if x - 1 < 0 or self.tileMap[y][x - 1] is None:
                    ports[f"{x},{y}"].append(tile.getWestSidePorts())
        return ports

    def __iter__(self) -> Generator[tuple[tuple[int, int], Tile], None, None]:
        """Iterate over all sub-tiles in the supertile."""
        for x, row in enumerate(self.tileMap):
            for y, tile in enumerate(row):
                if tile is not None:
                    yield (x, y), tile

    def get_internal_connections(self) -> list[tuple[list[TilePort], int, int]]:
        """Return all the internal connections of the supertile.

        Returns
        -------
        list[tuple[list[TilePort], int, int]]
            A list of tuples which contains the internal connected port
            and the x and y coordinate of the tile.
        """
        internal_connections = []
        for y, row in enumerate(self.tileMap):
            for x, tile in enumerate(row):
                if tile is None:
                    continue
                north, south = y + self.north_step, y - self.north_step
                if (
                    0 <= north < len(self.tileMap)
                    and self.tileMap[north][x] is not None
                ):
                    internal_connections.append((tile.getNorthSidePorts(), x, y))
                if (
                    0 <= x + 1 < len(self.tileMap[0])
                    and self.tileMap[y][x + 1] is not None
                ):
                    internal_connections.append((tile.getEastSidePorts(), x, y))
                if (
                    0 <= south < len(self.tileMap)
                    and self.tileMap[south][x] is not None
                ):
                    internal_connections.append((tile.getSouthSidePorts(), x, y))
                if (
                    0 <= x - 1 < len(self.tileMap[0])
                    and self.tileMap[y][x - 1] is not None
                ):
                    internal_connections.append((tile.getWestSidePorts(), x, y))
        return internal_connections

    def get_anchor_tile_coords(self) -> tuple[int, int]:
        """Return the local (x, y) of the first non-None tile in row-major order.

        `generateFabric` scans the grid in the same order, so the anchor is the
        child it meets first and where it instantiates the supertile wrapper.

        Returns
        -------
        tuple[int, int]
            `(x, y)` in local supertile coordinates.

        Raises
        ------
        ValueError
            If the supertile contains no tiles.
        """
        for y, row in enumerate(self.tileMap):
            for x, tile in enumerate(row):
                if tile is not None:
                    return x, y
        raise ValueError(f"SuperTile '{self.name}' has no tiles")

    def get_master_tile_coords(self) -> tuple[int, int]:
        """Return the (x, y) coordinates of the master tile in local space.

        The master tile is either:
        - The tile explicitly marked with `MASTER` in the supertile CSV
          (stored in `master_tile_coords`), or
        - The easternmost tile of the southernmost occupied row.

        The implicit rule is stated in compass terms rather than as an index
        order because the master selects a physical child: `origin` decides
        which end of `tileMap` is south, so a row-major scan would name
        different children for the same supertile definition under the two
        origins, and the coordinate it returns would be identical either way.

        Config bits for the supertile switch matrix and BELs are chained
        through this tile's frame path, and the BEL placement (nextpnr model,
        bitstream spec) is anchored here. This is distinct from the supertile's
        structural anchor tile, `get_anchor_tile_coords`, which is index-based
        because it must match the order `generateFabric` scans the grid in.

        Returns
        -------
        tuple[int, int]
            `(x, y)` in local supertile coordinates.

        Raises
        ------
        ValueError
            If the supertile contains no tiles.
        """
        if self.master_tile_coords is not None:
            return self.master_tile_coords

        south_to_north = (
            range(len(self.tileMap))
            if self.north_step == 1
            else range(len(self.tileMap) - 1, -1, -1)
        )
        for y in south_to_north:
            occupied = [x for x, tile in enumerate(self.tileMap[y]) if tile is not None]
            if occupied:
                return max(occupied), y

        raise ValueError(
            f"SuperTile '{self.name}' has no tiles; cannot determine master tile"
        )

    def get_all_sjump_ports(self) -> list[tuple[int, int, TilePort]]:
        """Return all SJUMP OUTPUT ports across every child tile.

        Returns
        -------
        list[tuple[int, int, TilePort]]
            Each entry is `(local_x, local_y, port)` for every OUTPUT port
            with `wire_direction == Direction.SJUMP` in any child tile.
        """
        result = []
        for y, row in enumerate(self.tileMap):
            for x, tile in enumerate(row):
                if tile is None:
                    continue
                for p in tile.get_sjump_ports():
                    if p.is_output:
                        result.append((x, y, p))
        return result

    def get_all_input_sjump_ports(self) -> list[tuple[int, int, TilePort]]:
        """Return all SJUMP INPUT ports across every child tile.

        Returns
        -------
        list[tuple[int, int, TilePort]]
            Each entry is `(local_x, local_y, port)` for every INPUT port
            with `wire_direction == Direction.SJUMP` in any child tile.
        """
        result = []
        for y, row in enumerate(self.tileMap):
            for x, tile in enumerate(row):
                if tile is None:
                    continue
                for p in tile.get_sjump_ports():
                    if p.is_input:
                        result.append((x, y, p))
        return result

    def get_matrix_port_names(self) -> tuple[set[str], set[str]]:
        """Return the valid source and sink names for the supertile switch matrix.

        The names mirror what `gen_super_tile_switch_matrix` declares as matrix
        ports, so they form the authoritative set against which a
        `supertile_matrix` file is validated. Constant sources (`GND0` etc.)
        are not included here; callers add them separately.

        Returns
        -------
        tuple[set[str], set[str]]
            `(valid_sources, valid_sinks)` where sources drive the matrix muxes
            (child OUTPUT SJUMP wires and BEL outputs) and sinks are the mux
            outputs (BEL inputs and child INPUT SJUMP wires).
        """
        valid_sources: set[str] = set()
        valid_sinks: set[str] = set()

        for row in self.tileMap:
            for tile in row:
                if tile is None:
                    continue
                for p in tile.get_sjump_ports():
                    names = {f"{tile.name}_{p.name}{k}" for k in range(p.wire_count)}
                    if p.is_output:
                        valid_sources |= names
                    else:
                        valid_sinks |= names

        for bel in self.bels:
            valid_sinks.update(p.name for p in bel.input_ports)
            valid_sources.update(p.name for p in bel.output_ports)

        return valid_sources, valid_sinks

    @property
    def directory(self) -> Path:
        """The directory the supertile's wrapper and its child tiles sit in.

        Returns
        -------
        Path
            What `super_tile_directory` returns for this supertile.
        """
        return super_tile_directory(self.name, self.tileDir, self.tiles)

    @property
    def total_config_bits(self) -> int:
        """Return the supertile's config bits: switch matrix bits plus BEL bits."""
        return self.supertile_matrix_config_bits + sum(b.configBit for b in self.bels)

    @property
    def supertile_matrix_dir(self) -> Path | None:
        """Return the supertile switch matrix file, or None if there is none."""
        return None if self.switch_matrix is None else self.switch_matrix.matrix_file

    @property
    def supertile_matrix_config_bits(self) -> int:
        """Return the supertile switch matrix config-bit count (0 if no matrix)."""
        return 0 if self.switch_matrix is None else self.switch_matrix.no_config_bits

    @property
    def max_width(self) -> int:
        """Return the maximum width of the supertile."""
        return max(len(i) for i in self.tileMap)

    @property
    def max_height(self) -> int:
        """Return the maximum height of the supertile."""
        return len(self.tileMap)

    def get_min_die_area(
        self,
        x_pitch: Decimal,
        y_pitch: Decimal,
        x_pin_thickness_mult: Decimal = Decimal(1),
        y_pin_thickness_mult: Decimal = Decimal(1),
        edge_offset: int = 2,
    ) -> tuple[Decimal, Decimal]:
        """Calculate minimum SuperTile dimensions based on IO pin track requirements.

        Takes the maximum per-side IO pin count across all constituent subtiles
        as a conservative upper bound, then derives the minimum physical width
        and height required.

        See `Tile.get_min_die_area` for the track-based derivation.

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
        edge_offset : int
            Reserved tracks at tile edge, by default 2.

        Returns
        -------
        tuple[Decimal, Decimal]
            (min_width, min_height)
        """
        max_north = 0
        max_south = 0
        max_west = 0
        max_east = 0

        for subtile in self.tiles:
            max_north = max(max_north, subtile.get_port_count(Side.NORTH))
            max_south = max(max_south, subtile.get_port_count(Side.SOUTH))
            max_west = max(max_west, subtile.get_port_count(Side.WEST))
            max_east = max(max_east, subtile.get_port_count(Side.EAST))

        x_io_count = Decimal(max(max_north, max_south))
        min_width_io = (x_io_count * x_pin_thickness_mult + edge_offset) * x_pitch

        y_io_count = Decimal(max(max_west, max_east))
        min_height_io = (y_io_count * y_pin_thickness_mult + edge_offset) * y_pitch

        return min_width_io, min_height_io
