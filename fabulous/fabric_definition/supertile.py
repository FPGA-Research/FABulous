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
from fabulous.fabric_definition.define import Side
from fabulous.fabric_definition.port import TilePort
from fabulous.fabric_definition.switch_matrix import SwitchMatrix
from fabulous.fabric_definition.tile import Tile


def super_tile_directory(name: str, tile_dir: Path, tiles: list[Tile]) -> Path:
    """Return the directory a supertile's wrapper and its child tiles sit in.

    A supertile declared inside `fabric.csv` has no CSV of its own, so its
    directory is the parent of its first child's, where `generate_super_tile`
    expects it. A free function because the parser needs it before the
    `SuperTile` exists.

    Parameters
    ----------
    name : str
        The supertile's name.
    tile_dir : Path
        The CSV the supertile is defined in, which `SuperTile.tile_dir` holds.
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
    tile_dir : Path
        Path to the tile directory.
    tiles : list[Tile]
        The list of tiles that make up the super tile.
    tile_map : list[list[Tile | None]]
        The map of the tiles that make up the super tile. A `None` cell is a
        hole in the supertile's bounding box.
    bels : list[Bel]
        The list of bels of that the super tile contains
    with_user_clk : bool
        Whether the super tile has a userCLK port. Default is False.
    switch_matrix : SwitchMatrix | None
        The supertile switch matrix (source file, connectivity, config bits), or
        None if the supertile has no switch matrix.
    master_tile_coords : tuple[int, int] | None
        Local (x, y) of the master tile. Explicitly set via the `MASTER` token
        in the supertile CSV, or computed as the last non-None tile in row-major
        order if no MASTER is present.  All supertile config bits and BELs are
        anchored to this tile.
    config_mem : ConfigMem
        The supertile's own bits, placed in the crosspoints its master tile
        leaves free.
    """

    name: str
    tile_dir: Path
    tiles: list[Tile]
    tile_map: list[list[Tile | None]]
    bels: list[Bel] = field(default_factory=list)
    with_user_clk: bool = False
    switch_matrix: SwitchMatrix | None = None
    master_tile_coords: tuple[int, int] | None = None
    config_mem: ConfigMem = field(kw_only=True)

    def __post_init__(self) -> None:
        """Reject a `tile_map` with no tile, which has neither anchor nor master.

        Raises
        ------
        ValueError
            If `tile_map` holds no tile.
        """
        if not any(tile is not None for row in self.tile_map for tile in row):
            raise ValueError(f"SuperTile '{self.name}' has no tiles")

    def tile_at(self, x: int, y: int) -> Tile:
        """Return the sub-tile at local `(x, y)`, which must be occupied.

        `tile_map` has holes for non-rectangular supertiles. Use this where the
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
        tile = self.tile_map[y][x]
        if tile is None:
            raise ValueError(f"SuperTile {self.name} has no tile at ({x}, {y}).")
        return tile

    def get_ports_around_tile(self) -> dict[str, list[list[TilePort]]]:
        """Return all the ports that are around the supertile.

        The dictionary key is the location of where the tile is located in the
        supertile map with the format of "X{x}Y{y}",
        where x is the x coordinate of the tile and y is the y coordinate of the tile.
        The top left tile will have key "00".

        Returns
        -------
        dict[str, list[list[TilePort]]]
            The dictionary of the ports around the super tile.
        """
        ports = {}
        for y, row in enumerate(self.tile_map):
            for x, tile in enumerate(row):
                if tile is None:
                    continue
                ports[f"{x},{y}"] = []
                if y - 1 < 0 or self.tile_map[y - 1][x] is None:
                    ports[f"{x},{y}"].append(tile.get_north_side_ports())
                if x + 1 >= len(self.tile_map[y]) or self.tile_map[y][x + 1] is None:
                    ports[f"{x},{y}"].append(tile.get_east_side_ports())
                if y + 1 >= len(self.tile_map) or self.tile_map[y + 1][x] is None:
                    ports[f"{x},{y}"].append(tile.get_south_side_ports())
                if x - 1 < 0 or self.tile_map[y][x - 1] is None:
                    ports[f"{x},{y}"].append(tile.get_west_side_ports())
        return ports

    def __iter__(self) -> Generator[tuple[tuple[int, int], Tile], None, None]:
        """Iterate over all sub-tiles in the supertile."""
        for x, row in enumerate(self.tile_map):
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
        for y, row in enumerate(self.tile_map):
            for x, tile in enumerate(row):
                if tile is None:
                    continue
                if (
                    0 <= y - 1 < len(self.tile_map)
                    and self.tile_map[y - 1][x] is not None
                ):
                    internal_connections.append((tile.get_north_side_ports(), x, y))
                if (
                    0 <= x + 1 < len(self.tile_map[0])
                    and self.tile_map[y][x + 1] is not None
                ):
                    internal_connections.append((tile.get_east_side_ports(), x, y))
                if (
                    0 <= y + 1 < len(self.tile_map)
                    and self.tile_map[y + 1][x] is not None
                ):
                    internal_connections.append((tile.get_south_side_ports(), x, y))
                if (
                    0 <= x - 1 < len(self.tile_map[0])
                    and self.tile_map[y][x - 1] is not None
                ):
                    internal_connections.append((tile.get_west_side_ports(), x, y))
        return internal_connections

    def get_anchor_tile_coords(self) -> tuple[int, int]:
        """Return the local (x, y) of the first non-None tile in row-major order.

        `generate_fabric` scans the grid in the same order, so the anchor is the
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
        for y, row in enumerate(self.tile_map):
            for x, tile in enumerate(row):
                if tile is not None:
                    return x, y
        raise ValueError(f"SuperTile '{self.name}' has no tiles")

    def get_master_tile_coords(self) -> tuple[int, int]:
        """Return the (x, y) coordinates of the master tile in local space.

        The master tile is either:
        - The tile explicitly marked with `MASTER` in the supertile CSV
          (stored in `master_tile_coords`), or
        - The last non-None tile in row-major order if no MASTER was specified.

        Config bits for the supertile switch matrix and BELs are chained
        through this tile's frame path, and the BEL placement (nextpnr model,
        bitstream spec) is anchored here. This is distinct from the supertile's
        structural *anchor* tile (`get_anchor_tile_coords`, where `gen_fabric`
        places the wrapper instance); the master and the anchor are usually different
        tiles (e.g. DSP master = `DSP_bot`, anchor = `DSP_top`).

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
        mx, my = 0, 0
        found = False
        for y, row in enumerate(self.tile_map):
            for x, tile in enumerate(row):
                if tile is not None:
                    mx, my = x, y
                    found = True
        if not found:
            raise ValueError(
                f"SuperTile '{self.name}' has no tiles; cannot determine master tile"
            )
        return mx, my

    def get_all_sjump_ports(self) -> list[tuple[int, int, TilePort]]:
        """Return all SJUMP OUTPUT ports across every child tile.

        Returns
        -------
        list[tuple[int, int, TilePort]]
            Each entry is `(local_x, local_y, port)` for every OUTPUT port
            with `wire_direction == Direction.SJUMP` in any child tile.
        """
        result = []
        for y, row in enumerate(self.tile_map):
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
        for y, row in enumerate(self.tile_map):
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

        for row in self.tile_map:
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
        return super_tile_directory(self.name, self.tile_dir, self.tiles)

    @property
    def total_config_bits(self) -> int:
        """Return the supertile's config bits: switch matrix bits plus BEL bits."""
        return self.supertile_matrix_config_bits + sum(b.config_bit for b in self.bels)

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
        return max(len(i) for i in self.tile_map)

    @property
    def max_height(self) -> int:
        """Return the maximum height of the supertile."""
        return len(self.tile_map)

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
