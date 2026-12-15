"""Tile geometry generation and management for FABulous FPGA tiles.

This module provides the `TileGeometry` class for representing and generating the
geometric layout of FPGA tiles, including switch matrices, BELs, and interconnect wires.
It handles both direct connections to neighboring tiles and complex stair-like routing
for longer-distance connections.
"""

from _csv import Writer
from collections import Counter
from dataclasses import dataclass, field

from fabulous.custom_exception import InvalidPortTypeError
from fabulous.fabric_definition.bel import Bel
from fabulous.fabric_definition.define import Direction, Side
from fabulous.fabric_definition.tile import Tile
from fabulous.geometry_generator.bel_geometry import BelGeometry
from fabulous.geometry_generator.geometry_obj import Border, Location
from fabulous.geometry_generator.port_geometry import PortGeometry
from fabulous.geometry_generator.sm_geometry import SmGeometry
from fabulous.geometry_generator.wire_geometry import (
    StairWires,
    WireConstraints,
    WireGeometry,
)


@dataclass
class TileGeometry:
    """A data structure representing the geometry of a tile.

    Initializes all attributes to default values: empty name, zero dimensions,
    no border, and empty lists for geometric components.

    Attributes
    ----------
    name : str
        Name of the tile
    width : int
        Width of the tile
    height : int
        Height of the tile
    border : Border
        Border of the fabric the tile is on
    wire_constraints : WireConstraints
        Wire constraints of the tile
    neighbour_constraints : WireConstraints | None
        Wire constraints of neighbouring tiles
    neighbour_name : str | None
        Name of the tile whose constraints `neighbour_constraints` holds
    sm_geometry : SmGeometry
        Geometry of the tiles switch matrix
    bel_geom_list : list[BelGeometry]
        List of the geometries of the tiles bels
    wire_geom_list : list[WireGeometry]
        List of the geometries of the tiles wires
    stair_wires_list : list[StairWires]
        List of the stair-like wires of the tile
    stair_wire_offset : int
        Offset for stair wires, relative to regular wires
        Should be relatively small, to prevent generating stair wires overlapping with
        regular wires.
    curr_port_group_id : int
        Current port group ID being processed
    queued_adjustment_bottom : int
        Queued adjustment for bottom positioning
    queued_adjustment_left : int
        Queued adjustment for left positioning
    reserve_stair_space_bottom : bool
        Whether to reserve space at bottom for stair wires
    reserve_stair_space_left : bool
        Whether to reserve space at left for stair wires
    east_middle_y : int
        Middle Y coordinate for east side
    north_middle_x : int
        Middle X coordinate for north side
    south_middle_x : int
        Middle X coordinate for south side
    west_middle_y : int
        Middle Y coordinate for west side
    """

    name: str = ""
    width: int = 0
    height: int = 0
    border: Border = Border.NONE
    wire_constraints: WireConstraints = field(default_factory=WireConstraints)
    neighbour_constraints: WireConstraints | None = None
    neighbour_name: str | None = None
    sm_geometry: SmGeometry = field(default_factory=SmGeometry)
    bel_geom_list: list[BelGeometry] = field(default_factory=list)
    wire_geom_list: list[WireGeometry] = field(default_factory=list)
    stair_wires_list: list[StairWires] = field(default_factory=list)
    stair_wire_offset: int = 1
    curr_port_group_id: int = 0
    queued_adjustment_bottom: int = 0
    queued_adjustment_left: int = 0
    reserve_stair_space_bottom: bool = False
    reserve_stair_space_left: bool = False
    east_middle_y: int = 0
    north_middle_x: int = 0
    south_middle_x: int = 0
    west_middle_y: int = 0

    def generate_geometry(
        self, tile: Tile, padding: int, extra_bels: list[Bel]
    ) -> None:
        """Generate the geometry for a tile.

        Creates geometric representations for all BELs and the switch matrix,
        then calculates the overall tile dimensions based on the generated components
        and padding requirements.

        Parameters
        ----------
        tile : Tile
            The `Tile` object to generate geometry for
        padding : int
            The padding space to add around components
        extra_bels : list[Bel]
            Additional BELs to draw in this tile (e.g. a supertile-level BEL
            hosted in this tile when it is the supertile's master tile).
        """
        self.name = tile.name

        for bel in [*tile.bels, *extra_bels]:
            bel_geom = BelGeometry()
            bel_geom.generate_geometry(bel, padding)
            self.bel_geom_list.append(bel_geom)

        self.sm_geometry.generate_geometry(
            tile, self.border, self.bel_geom_list, padding
        )

        max_bel_width = max([bel_geom.width for bel_geom in self.bel_geom_list] + [0])
        self.width = (
            self.sm_geometry.rel_x
            + self.sm_geometry.width
            + 2 * padding
            + max_bel_width
        )

        self.height = (
            self.sm_geometry.rel_y
            + self.sm_geometry.height
            + max(
                self.sm_geometry.east_wires_reserved_height,
                self.sm_geometry.west_wires_reserved_height,
            )
            + 2 * padding
        )

    def adjust_dimensions(
        self,
        max_width_in_column: int,
        max_height_in_row: int,
        max_sm_width_in_column: int,
        max_sm_rel_x_in_column: int,
    ) -> None:
        """Adjust tile dimensions to match maximum values in fabric grid.

        Normalizes the tile dimensions and switch matrix positioning to align
        with the maximum dimensions found in the same fabric column/row,
        ensuring uniform tile sizing across the fabric.

        Parameters
        ----------
        max_width_in_column : int
            Maximum width among tiles in the same column
        max_height_in_row : int
            Maximum height among tiles in the same row
        max_sm_width_in_column : int
            Maximum switch matrix width in the same column
        max_sm_rel_x_in_column : int
            Maximum switch matrix relative X position in the same column
        """
        self.width = max_width_in_column
        self.height = max_height_in_row
        self.sm_geometry.width = max_sm_width_in_column  # TODO: needed?
        self.sm_geometry.rel_x = max_sm_rel_x_in_column

        # TODO: dim.smWidth = dim.smWidth*2 if dim.smWidth*2 < maxSmWidths[j]
        # else dim.smWidth

    def adjust_sm_pos(self, lowest_sm_y_in_row: int, padding: int) -> None:
        """Ajusts the position of the switch matrix.

        This is done by using the lowest Y coordinate of any switch matrix in the same
        row for reference.

        After this step is completed for all switch matrices, their southern edge will
        be on the same Y coordinate, allowing for easier inter-tile routing.
        """
        current_sm_y = self.sm_geometry.rel_y + self.sm_geometry.height
        additional_offset = lowest_sm_y_in_row - current_sm_y
        self.sm_geometry.rel_y += additional_offset

        self.set_bel_positions(padding)

        # Bel positions are set by now, so the bel ports
        # of the switch matrix can be generated now.
        self.sm_geometry.generate_bel_ports(self.bel_geom_list)

    def set_bel_positions(self, padding: int) -> None:
        """Set BEL positions."""
        bel_padding = padding // 2
        bel_x = self.sm_geometry.rel_x + self.sm_geometry.width + padding
        bel_y = self.sm_geometry.rel_y + bel_padding
        for bel_geom in self.bel_geom_list:
            bel_geom.adjust_pos(bel_x, bel_y)
            bel_y += bel_geom.height
            bel_y += bel_padding

    def generate_wires(self, padding: int) -> None:
        """Generate all wire geometries for the tile.

        Creates wire geometries for BEL connections, direct connections to
        neighboring tiles, and indirect connections requiring stair-like routing.
        Ensures proper alignment of wire positions across different tile types.

        Parameters
        ----------
        padding : int
            The padding space to add around wire routing
        """
        self.generate_bel_wires()
        self.generate_direct_wires(padding)

        # This adjustment is done to ensure that wires
        # in tiles with less/more direct north than
        # south wires (and the same with east/west)
        # align, such as in some super-tiles.
        self.north_middle_x = min(self.north_middle_x, self.south_middle_x)
        self.south_middle_x = min(self.north_middle_x, self.south_middle_x)
        self.east_middle_y = max(self.east_middle_y, self.west_middle_y)
        self.west_middle_y = max(self.east_middle_y, self.west_middle_y)

        self.generate_indirect_wires()

    def generate_bel_wires(self) -> None:
        """Generate the wires between the switch matrix and its bels."""
        for bel_geom in self.bel_geom_list:
            bel_to_sm_distance_x = bel_geom.rel_x - (
                self.sm_geometry.rel_x + self.sm_geometry.width
            )

            for port_geom in bel_geom.internal_port_geoms:
                wire_name = f"{port_geom.source_name} ⟶ {port_geom.dest_name}"
                wire_geom = WireGeometry(wire_name)
                start = Location(
                    port_geom.rel_x + bel_geom.rel_x, port_geom.rel_y + bel_geom.rel_y
                )
                end = Location(
                    port_geom.rel_x + bel_geom.rel_x - bel_to_sm_distance_x,
                    port_geom.rel_y + bel_geom.rel_y,
                )
                wire_geom.add_path_loc(start)
                wire_geom.add_path_loc(end)
                self.wire_geom_list.append(wire_geom)

    def generate_direct_wires(self, padding: int) -> None:
        """Generate wires to neighbouring tiles, which are straightforward to generate.

        Parameters
        ----------
        padding : int
            The padding value to use for wire generation

        Raises
        ------
        InvalidPortTypeError
            If a port with offset 1 has no tile side defined
        ValueError
            If a side has more direct wires than the neighbour has positions
        """
        self.north_middle_x = self.sm_geometry.rel_x - padding
        self.south_middle_x = self.sm_geometry.rel_x - padding
        self.east_middle_y = self.sm_geometry.rel_y + self.sm_geometry.height + padding
        self.west_middle_y = self.sm_geometry.rel_y + self.sm_geometry.height + padding

        align_north_south = (
            self.border == Border.NORTHSOUTH and self.neighbour_constraints is not None
        )
        align_east_west = (
            self.border == Border.EASTWEST and self.neighbour_constraints is not None
        )
        direct_wire_counts = Counter(
            port_geom.side_of_tile
            for port_geom in self.sm_geometry.port_geoms
            if abs(port_geom.offset) == 1
        )
        aligned_positions: list[tuple[Side, list[int]]] = []

        if align_north_south:
            wire_north_positions = sorted(
                self.neighbour_constraints.south_positions, reverse=True
            )
            wire_south_positions = sorted(
                self.neighbour_constraints.north_positions, reverse=True
            )
            aligned_positions += [
                (Side.NORTH, wire_north_positions),
                (Side.SOUTH, wire_south_positions),
            ]
            north_iter = iter(wire_north_positions)
            south_iter = iter(wire_south_positions)
            self.north_middle_x = next(north_iter, self.north_middle_x)
            self.south_middle_x = next(south_iter, self.south_middle_x)
        else:
            north_iter = iter(())
            south_iter = iter(())

        if align_east_west:
            wire_east_positions = sorted(self.neighbour_constraints.west_positions)
            wire_west_positions = sorted(self.neighbour_constraints.east_positions)
            aligned_positions += [
                (Side.EAST, wire_east_positions),
                (Side.WEST, wire_west_positions),
            ]
            east_iter = iter(wire_east_positions)
            west_iter = iter(wire_west_positions)
            self.east_middle_y = next(east_iter, self.east_middle_y)
            self.west_middle_y = next(west_iter, self.west_middle_y)
        else:
            east_iter = iter(())
            west_iter = iter(())

        for side, positions in aligned_positions:
            if direct_wire_counts[side] > len(positions):
                raise ValueError(
                    f"{self.name} has more {side.name} direct wires than its "
                    f"neighbour {self.neighbour_name} provides positions; geometry "
                    "cannot align them."
                )

        for port_geom in self.sm_geometry.port_geoms:
            if abs(port_geom.offset) != 1:
                continue
            wire_name = f"{port_geom.source_name} ⟶ {port_geom.dest_name}"
            wire_geom = WireGeometry(wire_name)

            if port_geom.side_of_tile == Side.NORTH:
                start_x = self.sm_geometry.rel_x
                start_y = self.sm_geometry.rel_y + port_geom.rel_y
                wire_geom.add_path_loc(Location(start_x, start_y))

                middle_y = self.sm_geometry.rel_y + port_geom.rel_y
                wire_geom.add_path_loc(Location(self.north_middle_x, middle_y))

                end_x = self.north_middle_x
                end_y = 0
                wire_geom.add_path_loc(Location(end_x, end_y))
                self.wire_constraints.north_positions.append(self.north_middle_x)

                if align_north_south:
                    self.north_middle_x = next(north_iter, self.north_middle_x - 1)
                else:
                    self.north_middle_x -= 1

            elif port_geom.side_of_tile == Side.SOUTH:
                start_x = self.sm_geometry.rel_x
                start_y = self.sm_geometry.rel_y + port_geom.rel_y
                wire_geom.add_path_loc(Location(start_x, start_y))

                middle_y = self.sm_geometry.rel_y + port_geom.rel_y
                wire_geom.add_path_loc(Location(self.south_middle_x, middle_y))

                end_x = self.south_middle_x
                end_y = self.height
                wire_geom.add_path_loc(Location(end_x, end_y))
                self.wire_constraints.south_positions.append(self.south_middle_x)

                if align_north_south:
                    self.south_middle_x = next(south_iter, self.south_middle_x - 1)
                else:
                    self.south_middle_x -= 1

            elif port_geom.side_of_tile == Side.EAST:
                start_x = self.sm_geometry.rel_x + port_geom.rel_x
                start_y = self.sm_geometry.rel_y + self.sm_geometry.height
                wire_geom.add_path_loc(Location(start_x, start_y))

                middle_x = self.sm_geometry.rel_x + port_geom.rel_x
                wire_geom.add_path_loc(Location(middle_x, self.east_middle_y))

                end_x = self.width
                end_y = self.east_middle_y
                wire_geom.add_path_loc(Location(end_x, end_y))
                self.wire_constraints.east_positions.append(self.east_middle_y)

                if align_east_west:
                    self.east_middle_y = next(east_iter, self.east_middle_y + 1)
                else:
                    self.east_middle_y += 1

            elif port_geom.side_of_tile == Side.WEST:
                start_x = self.sm_geometry.rel_x + port_geom.rel_x
                start_y = self.sm_geometry.rel_y + self.sm_geometry.height
                wire_geom.add_path_loc(Location(start_x, start_y))

                middle_x = self.sm_geometry.rel_x + port_geom.rel_x
                wire_geom.add_path_loc(Location(middle_x, self.west_middle_y))

                end_x = 0
                end_y = self.west_middle_y
                wire_geom.add_path_loc(Location(end_x, end_y))
                self.wire_constraints.west_positions.append(self.west_middle_y)

                if align_east_west:
                    self.west_middle_y = next(west_iter, self.west_middle_y + 1)
                else:
                    self.west_middle_y += 1

            else:
                raise InvalidPortTypeError(
                    f"Port with offset 1 and no tile side! {port_geom}"
                )

            self.wire_geom_list.append(wire_geom)

    def generate_indirect_wires(self) -> None:
        """Generate wires to non-neighbouring tiles.

        These wires require staircase-like routing patterns to reach tiles
        that are not direct neighbors (offset >= 2). The routing varies
        by tile side and wire direction.

        Raises
        ------
        InvalidPortTypeError
            If a port has abs(offset) > 1 but no tile side assigned.
        """
        for port_geom in self.sm_geometry.port_geoms:
            if abs(port_geom.offset) < 2:
                continue

            if port_geom.side_of_tile == Side.NORTH:
                self.indirect_north_side_wire(port_geom)
            elif port_geom.side_of_tile == Side.SOUTH:
                self.indirect_south_side_wire(port_geom)
            elif port_geom.side_of_tile == Side.EAST:
                self.indirect_east_side_wire(port_geom)
            elif port_geom.side_of_tile == Side.WEST:
                self.indirect_west_side_wire(port_geom)
            else:
                raise InvalidPortTypeError(
                    f"Port with abs(offset) > 1 and no tile side! {port_geom}"
                )

    def indirect_north_side_wire(self, port_geom: PortGeometry) -> None:
        """Generate indirect wires with stair-like routing.

        Creates staircase-shaped wire routing for connections that span multiple tiles
        northward. Manages stair wire generation and space reservation based on
        wire direction and grouping.

        Parameters
        ----------
        port_geom : PortGeometry
            The port geometry defining the wire characteristics
        """
        generate_north_south_stair_wire = (
            self.border != Border.NORTHSOUTH and self.border != Border.CORNER
        )

        # with a new group of ports, there will be the
        # need for a new stair-like wire for that group
        if (
            generate_north_south_stair_wire
            and self.curr_port_group_id != port_geom.group_id
        ):
            self.curr_port_group_id = port_geom.group_id

            if self.reserve_stair_space_left:
                self.reserve_stair_space_left = False
                last_stair = self.stair_wires_list[-1]
                last_stair_width = last_stair.group_wires * (abs(last_stair.offset) - 1)
                self.north_middle_x -= last_stair_width

            x_offset = 0
            if port_geom.wire_direction == Direction.SOUTH:
                self.reserve_stair_space_left = True
                x_offset = port_geom.group_wires * abs(port_geom.offset) - 1

            stair_wires_name = f"({port_geom.source_name} ⟶ {port_geom.dest_name})"
            stair_wires = StairWires(stair_wires_name)
            stair_wires.generate_geometry(
                self.north_middle_x - x_offset,
                self.sm_geometry.south_ports_top_y
                + self.sm_geometry.rel_y
                - self.stair_wire_offset,
                port_geom.offset,
                port_geom.wire_direction,
                port_geom.group_wires,
                self.width,
                self.height,
            )
            self.stair_wires_list.append(stair_wires)
            self.wire_constraints.add_constraints_of(stair_wires)

            if port_geom.wire_direction == Direction.NORTH:
                stair_reserved_width = port_geom.group_wires * (
                    abs(port_geom.offset) - 1
                )
                self.north_middle_x -= stair_reserved_width

        wire_name = f"{port_geom.source_name} ⟶ {port_geom.dest_name}"
        wire_geom = WireGeometry(wire_name)
        start = Location(self.north_middle_x, 0)
        middle = Location(self.north_middle_x, self.sm_geometry.rel_y + port_geom.rel_y)
        end = Location(self.sm_geometry.rel_x, self.sm_geometry.rel_y + port_geom.rel_y)
        wire_geom.add_path_loc(start)
        wire_geom.add_path_loc(middle)
        wire_geom.add_path_loc(end)
        self.wire_geom_list.append(wire_geom)
        self.wire_constraints.north_positions.append(self.north_middle_x)
        self.north_middle_x -= 1

    def indirect_south_side_wire(self, port_geom: PortGeometry) -> None:
        """Generate indirect wires on the south side without creating stair-like wires.

        Creates L-shaped wire routing for southward connections. Unlike north side
        wires, this method only generates the connection wires and reserves space
        for stair wires created by the north side method.

        Parameters
        ----------
        port_geom : PortGeometry
            The port geometry defining the wire characteristics
        """
        generate_north_south_stair_wire = (
            self.border != Border.NORTHSOUTH and self.border != Border.CORNER
        )

        # with a new group of ports, there will be the
        # need for space for the generated stair-like wire
        if (
            generate_north_south_stair_wire
            and self.curr_port_group_id != port_geom.group_id
        ):
            self.curr_port_group_id = port_geom.group_id

            self.south_middle_x -= self.queued_adjustment_left
            stair_reserved_width = port_geom.group_wires * (abs(port_geom.offset) - 1)

            # depending on the direction, do the adjustment
            # now, or queue it - taking the different "bending"
            # of the stair-like wire into account.
            if port_geom.wire_direction == Direction.NORTH:
                self.queued_adjustment_left = stair_reserved_width

            if port_geom.wire_direction == Direction.SOUTH:
                self.south_middle_x -= stair_reserved_width
                self.queued_adjustment_left = 0

        wire_name = f"{port_geom.source_name} ⟶ {port_geom.dest_name}"
        wire_geom = WireGeometry(wire_name)
        start = Location(self.south_middle_x, self.height)
        middle = Location(self.south_middle_x, self.sm_geometry.rel_y + port_geom.rel_y)
        end = Location(self.sm_geometry.rel_x, self.sm_geometry.rel_y + port_geom.rel_y)
        wire_geom.add_path_loc(start)
        wire_geom.add_path_loc(middle)
        wire_geom.add_path_loc(end)
        self.wire_geom_list.append(wire_geom)
        self.wire_constraints.south_positions.append(self.south_middle_x)
        self.south_middle_x -= 1

    def indirect_east_side_wire(self, port_geom: PortGeometry) -> None:
        """Generate indirect wires on the east side of the tile with stair-like routing.

        Creates staircase-shaped wire routing for connections that span multiple tiles
        eastward. Manages stair wire generation and space reservation based on
        wire direction and grouping.

        Parameters
        ----------
        port_geom : PortGeometry
            The port geometry defining the wire characteristics
        """
        generate_east_west_stair_wire = (
            self.border != Border.EASTWEST and self.border != Border.CORNER
        )

        # with a new group of ports, there will be the
        # need for a new stair-like wire for that group
        if (
            generate_east_west_stair_wire
            and self.curr_port_group_id != port_geom.group_id
        ):
            self.curr_port_group_id = port_geom.group_id

            if self.reserve_stair_space_bottom:
                self.reserve_stair_space_bottom = False
                last_stair = self.stair_wires_list[-1]
                last_stair_width = last_stair.group_wires * (abs(last_stair.offset) - 1)
                self.east_middle_y += last_stair_width

            y_offset = 0
            if port_geom.wire_direction == Direction.WEST:
                self.reserve_stair_space_bottom = True
                y_offset = port_geom.group_wires * abs(port_geom.offset) - 1

            stair_wires_name = f"({port_geom.source_name} ⟶ {port_geom.dest_name})"
            stair_wires = StairWires(stair_wires_name)
            stair_wires.generate_geometry(
                self.sm_geometry.west_ports_right_x
                + self.sm_geometry.rel_x
                + self.stair_wire_offset,
                self.east_middle_y + y_offset,
                port_geom.offset,
                port_geom.wire_direction,
                port_geom.group_wires,
                self.width,
                self.height,
            )
            self.stair_wires_list.append(stair_wires)
            self.wire_constraints.add_constraints_of(stair_wires)

            if port_geom.wire_direction == Direction.EAST:
                stair_reserved_width = port_geom.group_wires * (
                    abs(port_geom.offset) - 1
                )
                self.east_middle_y += stair_reserved_width

        wire_name = f"{port_geom.source_name} ⟶ {port_geom.dest_name}"
        wire_geom = WireGeometry(wire_name)
        start = Location(
            self.sm_geometry.rel_x + port_geom.rel_x,
            self.sm_geometry.rel_y + port_geom.rel_y,
        )
        middle = Location(self.sm_geometry.rel_x + port_geom.rel_x, self.east_middle_y)
        end = Location(self.width, self.east_middle_y)
        wire_geom.add_path_loc(start)
        wire_geom.add_path_loc(middle)
        wire_geom.add_path_loc(end)
        self.wire_geom_list.append(wire_geom)
        self.wire_constraints.east_positions.append(self.east_middle_y)
        self.east_middle_y += 1

    def indirect_west_side_wire(self, port_geom: PortGeometry) -> None:
        """Generate indirect wires on the west side without creating stair-like wires.

        Creates L-shaped wire routing for westward connections. Unlike east side
        wires, this method only generates the connection wires and reserves space
        for stair wires created by the east side method.

        Parameters
        ----------
        port_geom : PortGeometry
            The port geometry defining the wire characteristics
        """
        generate_east_west_stair_wire = (
            self.border != Border.EASTWEST and self.border != Border.CORNER
        )

        # with a new group of ports, there will be the
        # need for space for the generated stair-like wire
        if (
            generate_east_west_stair_wire
            and self.curr_port_group_id != port_geom.group_id
        ):
            self.curr_port_group_id = port_geom.group_id

            self.west_middle_y += self.queued_adjustment_bottom
            stair_reserved_height = port_geom.group_wires * (abs(port_geom.offset) - 1)

            # depending on the direction, do the adjustment
            # now, or queue it - taking the different "bending"
            # of the stair-like wire into account.
            if port_geom.wire_direction == Direction.EAST:
                self.queued_adjustment_bottom = stair_reserved_height

            if port_geom.wire_direction == Direction.WEST:
                self.west_middle_y += stair_reserved_height
                self.queued_adjustment_bottom = 0

        wire_name = f"{port_geom.source_name} ⟶ {port_geom.dest_name}"
        wire_geom = WireGeometry(wire_name)
        start = Location(0, self.west_middle_y)
        middle = Location(self.sm_geometry.rel_x + port_geom.rel_x, self.west_middle_y)
        end = Location(
            self.sm_geometry.rel_x + port_geom.rel_x,
            self.sm_geometry.rel_y + port_geom.rel_y,
        )
        wire_geom.add_path_loc(start)
        wire_geom.add_path_loc(middle)
        wire_geom.add_path_loc(end)
        self.wire_geom_list.append(wire_geom)
        self.wire_constraints.west_positions.append(self.west_middle_y)
        self.west_middle_y += 1

    def total_wire_lines(self) -> int:
        """Return the total amount of lines (segments) of wires of the tiles routing."""
        total_wire_lines = 0

        for wire_geom in self.wire_geom_list:
            lines = len(wire_geom.path) - 1
            total_wire_lines += lines

        for stair_wires in self.stair_wires_list:
            for wire_geom in stair_wires.wire_geoms:
                lines = len(wire_geom.path) - 1
                total_wire_lines += lines

        return total_wire_lines

    def save_to_csv(self, writer: "Writer") -> None:
        """Save tile geometry data to CSV format.

        Writes the tile geometry information including dimensions and all
        geometric components (switch matrix, BELs, wires, stair wires) to
        a CSV file using the provided writer.

        Parameters
        ----------
        writer : Writer
            The CSV writer object to use for output
        """
        writer.writerows(
            [
                ["TILE"],
                ["Name"] + [self.name],
                ["Width"] + [str(self.width)],
                ["Height"] + [str(self.height)],
                [],
            ]
        )
        self.sm_geometry.save_to_csv(writer)

        for bel_geometry in self.bel_geom_list:
            bel_geometry.save_to_csv(writer)

        for wire_geometry in self.wire_geom_list:
            wire_geometry.save_to_csv(writer)

        for stair_wires in self.stair_wires_list:
            stair_wires.save_to_csv(writer)

    def __repr__(self) -> str:
        """Return string representation of the tile geometry.

        Returns
        -------
        str
            String containing the width and height of the tile
        """
        return f"{self.width, self.height}"
