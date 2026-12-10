"""Tile geometry generation and management for FABulous FPGA tiles.

This module provides the `TileGeometry` class for representing and generating the
geometric layout of FPGA tiles, including switch matrices, BELs, and interconnect wires.
It handles both direct connections to neighboring tiles and complex stair-like routing
for longer-distance connections.
"""

from _csv import Writer
from collections import Counter
from dataclasses import dataclass, field

from fabulous.custom_exception import InvalidPortType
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
        belPadding = padding // 2
        belX = self.sm_geometry.rel_x + self.sm_geometry.width + padding
        belY = self.sm_geometry.rel_y + belPadding
        for belGeom in self.bel_geom_list:
            belGeom.adjust_pos(belX, belY)
            belY += belGeom.height
            belY += belPadding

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
        for belGeom in self.bel_geom_list:
            belToSmDistanceX = belGeom.rel_x - (
                self.sm_geometry.rel_x + self.sm_geometry.width
            )

            for portGeom in belGeom.internal_port_geoms:
                wireName = f"{portGeom.source_name} ⟶ {portGeom.dest_name}"
                wireGeom = WireGeometry(wireName)
                start = Location(
                    portGeom.rel_x + belGeom.rel_x, portGeom.rel_y + belGeom.rel_y
                )
                end = Location(
                    portGeom.rel_x + belGeom.rel_x - belToSmDistanceX,
                    portGeom.rel_y + belGeom.rel_y,
                )
                wireGeom.add_path_loc(start)
                wireGeom.add_path_loc(end)
                self.wire_geom_list.append(wireGeom)

    def generate_direct_wires(self, padding: int) -> None:
        """Generate wires to neighbouring tiles, which are straightforward to generate.

        Parameters
        ----------
        padding : int
            The padding value to use for wire generation

        Raises
        ------
        InvalidPortType
            If a port with offset 1 has no tile side defined
        ValueError
            If a side has more direct wires than the neighbour has positions
        """
        self.north_middle_x = self.sm_geometry.rel_x - padding
        self.south_middle_x = self.sm_geometry.rel_x - padding
        self.east_middle_y = self.sm_geometry.rel_y + self.sm_geometry.height + padding
        self.west_middle_y = self.sm_geometry.rel_y + self.sm_geometry.height + padding

        alignNorthSouth = (
            self.border == Border.NORTHSOUTH and self.neighbour_constraints is not None
        )
        alignEastWest = (
            self.border == Border.EASTWEST and self.neighbour_constraints is not None
        )
        direct_wire_counts = Counter(
            portGeom.side_of_tile
            for portGeom in self.sm_geometry.port_geoms
            if abs(portGeom.offset) == 1
        )
        aligned_positions: list[tuple[Side, list[int]]] = []

        if alignNorthSouth:
            wireNorthPositions = sorted(
                self.neighbour_constraints.southPositions, reverse=True
            )
            wireSouthPositions = sorted(
                self.neighbour_constraints.northPositions, reverse=True
            )
            aligned_positions += [
                (Side.NORTH, wireNorthPositions),
                (Side.SOUTH, wireSouthPositions),
            ]
            northIter = iter(wireNorthPositions)
            southIter = iter(wireSouthPositions)
            self.north_middle_x = next(northIter, self.north_middle_x)
            self.south_middle_x = next(southIter, self.south_middle_x)
        else:
            northIter = iter(())
            southIter = iter(())

        if alignEastWest:
            wireEastPositions = sorted(self.neighbour_constraints.westPositions)
            wireWestPositions = sorted(self.neighbour_constraints.eastPositions)
            aligned_positions += [
                (Side.EAST, wireEastPositions),
                (Side.WEST, wireWestPositions),
            ]
            eastIter = iter(wireEastPositions)
            westIter = iter(wireWestPositions)
            self.east_middle_y = next(eastIter, self.east_middle_y)
            self.west_middle_y = next(westIter, self.west_middle_y)
        else:
            eastIter = iter(())
            westIter = iter(())

        for side, positions in aligned_positions:
            if direct_wire_counts[side] > len(positions):
                raise ValueError(
                    f"{self.name} has more {side.name} direct wires than its "
                    f"neighbour {self.neighbour_name} provides positions; geometry "
                    "cannot align them."
                )

        for portGeom in self.sm_geometry.port_geoms:
            if abs(portGeom.offset) != 1:
                continue
            wireName = f"{portGeom.source_name} ⟶ {portGeom.dest_name}"
            wireGeom = WireGeometry(wireName)

            if portGeom.side_of_tile == Side.NORTH:
                startX = self.sm_geometry.rel_x
                startY = self.sm_geometry.rel_y + portGeom.rel_y
                wireGeom.add_path_loc(Location(startX, startY))

                middleY = self.sm_geometry.rel_y + portGeom.rel_y
                wireGeom.add_path_loc(Location(self.north_middle_x, middleY))

                endX = self.north_middle_x
                endY = 0
                wireGeom.add_path_loc(Location(endX, endY))
                self.wire_constraints.northPositions.append(self.north_middle_x)

                if alignNorthSouth:
                    self.north_middle_x = next(northIter, self.north_middle_x - 1)
                else:
                    self.north_middle_x -= 1

            elif portGeom.side_of_tile == Side.SOUTH:
                startX = self.sm_geometry.rel_x
                startY = self.sm_geometry.rel_y + portGeom.rel_y
                wireGeom.add_path_loc(Location(startX, startY))

                middleY = self.sm_geometry.rel_y + portGeom.rel_y
                wireGeom.add_path_loc(Location(self.south_middle_x, middleY))

                endX = self.south_middle_x
                endY = self.height
                wireGeom.add_path_loc(Location(endX, endY))
                self.wire_constraints.southPositions.append(self.south_middle_x)

                if alignNorthSouth:
                    self.south_middle_x = next(southIter, self.south_middle_x - 1)
                else:
                    self.south_middle_x -= 1

            elif portGeom.side_of_tile == Side.EAST:
                startX = self.sm_geometry.rel_x + portGeom.rel_x
                startY = self.sm_geometry.rel_y + self.sm_geometry.height
                wireGeom.add_path_loc(Location(startX, startY))

                middleX = self.sm_geometry.rel_x + portGeom.rel_x
                wireGeom.add_path_loc(Location(middleX, self.east_middle_y))

                endX = self.width
                endY = self.east_middle_y
                wireGeom.add_path_loc(Location(endX, endY))
                self.wire_constraints.eastPositions.append(self.east_middle_y)

                if alignEastWest:
                    self.east_middle_y = next(eastIter, self.east_middle_y + 1)
                else:
                    self.east_middle_y += 1

            elif portGeom.side_of_tile == Side.WEST:
                startX = self.sm_geometry.rel_x + portGeom.rel_x
                startY = self.sm_geometry.rel_y + self.sm_geometry.height
                wireGeom.add_path_loc(Location(startX, startY))

                middleX = self.sm_geometry.rel_x + portGeom.rel_x
                wireGeom.add_path_loc(Location(middleX, self.west_middle_y))

                endX = 0
                endY = self.west_middle_y
                wireGeom.add_path_loc(Location(endX, endY))
                self.wire_constraints.westPositions.append(self.west_middle_y)

                if alignEastWest:
                    self.west_middle_y = next(westIter, self.west_middle_y + 1)
                else:
                    self.west_middle_y += 1

            else:
                raise InvalidPortType(
                    f"Port with offset 1 and no tile side! {portGeom}"
                )

            self.wire_geom_list.append(wireGeom)

    def generate_indirect_wires(self) -> None:
        """Generate wires to non-neighbouring tiles.

        These wires require staircase-like routing patterns to reach tiles
        that are not direct neighbors (offset >= 2). The routing varies
        by tile side and wire direction.

        Raises
        ------
        InvalidPortType
            If a port has abs(offset) > 1 but no tile side assigned.
        """
        for portGeom in self.sm_geometry.port_geoms:
            if abs(portGeom.offset) < 2:
                continue

            if portGeom.side_of_tile == Side.NORTH:
                self.indirect_north_side_wire(portGeom)
            elif portGeom.side_of_tile == Side.SOUTH:
                self.indirect_south_side_wire(portGeom)
            elif portGeom.side_of_tile == Side.EAST:
                self.indirect_east_side_wire(portGeom)
            elif portGeom.side_of_tile == Side.WEST:
                self.indirect_west_side_wire(portGeom)
            else:
                raise InvalidPortType(
                    f"Port with abs(offset) > 1 and no tile side! {portGeom}"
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
        generateNorthSouthStairWire = (
            self.border != Border.NORTHSOUTH and self.border != Border.CORNER
        )

        # with a new group of ports, there will be the
        # need for a new stair-like wire for that group
        if (
            generateNorthSouthStairWire
            and self.curr_port_group_id != port_geom.group_id
        ):
            self.curr_port_group_id = port_geom.group_id

            if self.reserve_stair_space_left:
                self.reserve_stair_space_left = False
                lastStair = self.stair_wires_list[-1]
                lastStairWidth = lastStair.groupWires * (abs(lastStair.offset) - 1)
                self.north_middle_x -= lastStairWidth

            x_offset = 0
            if port_geom.wire_direction == Direction.SOUTH:
                self.reserve_stair_space_left = True
                x_offset = port_geom.groupWires * abs(port_geom.offset) - 1

            stairWiresName = f"({port_geom.source_name} ⟶ {port_geom.dest_name})"
            stairWires = StairWires(stairWiresName)
            stairWires.generate_geometry(
                self.north_middle_x - x_offset,
                self.sm_geometry.south_ports_top_y
                + self.sm_geometry.rel_y
                - self.stair_wire_offset,
                port_geom.offset,
                port_geom.wire_direction,
                port_geom.groupWires,
                self.width,
                self.height,
            )
            self.stair_wires_list.append(stairWires)
            self.wire_constraints.add_constraints_of(stairWires)

            if port_geom.wire_direction == Direction.NORTH:
                stairReservedWidth = port_geom.groupWires * (abs(port_geom.offset) - 1)
                self.north_middle_x -= stairReservedWidth

        wireName = f"{port_geom.source_name} ⟶ {port_geom.dest_name}"
        wireGeom = WireGeometry(wireName)
        start = Location(self.north_middle_x, 0)
        middle = Location(self.north_middle_x, self.sm_geometry.rel_y + port_geom.rel_y)
        end = Location(self.sm_geometry.rel_x, self.sm_geometry.rel_y + port_geom.rel_y)
        wireGeom.add_path_loc(start)
        wireGeom.add_path_loc(middle)
        wireGeom.add_path_loc(end)
        self.wire_geom_list.append(wireGeom)
        self.wire_constraints.northPositions.append(self.north_middle_x)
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
        generateNorthSouthStairWire = (
            self.border != Border.NORTHSOUTH and self.border != Border.CORNER
        )

        # with a new group of ports, there will be the
        # need for space for the generated stair-like wire
        if (
            generateNorthSouthStairWire
            and self.curr_port_group_id != port_geom.group_id
        ):
            self.curr_port_group_id = port_geom.group_id

            self.south_middle_x -= self.queued_adjustment_left
            stairReservedWidth = port_geom.groupWires * (abs(port_geom.offset) - 1)

            # depending on the direction, do the adjustment
            # now, or queue it - taking the different "bending"
            # of the stair-like wire into account.
            if port_geom.wire_direction == Direction.NORTH:
                self.queued_adjustment_left = stairReservedWidth

            if port_geom.wire_direction == Direction.SOUTH:
                self.south_middle_x -= stairReservedWidth
                self.queued_adjustment_left = 0

        wireName = f"{port_geom.source_name} ⟶ {port_geom.dest_name}"
        wireGeom = WireGeometry(wireName)
        start = Location(self.south_middle_x, self.height)
        middle = Location(self.south_middle_x, self.sm_geometry.rel_y + port_geom.rel_y)
        end = Location(self.sm_geometry.rel_x, self.sm_geometry.rel_y + port_geom.rel_y)
        wireGeom.add_path_loc(start)
        wireGeom.add_path_loc(middle)
        wireGeom.add_path_loc(end)
        self.wire_geom_list.append(wireGeom)
        self.wire_constraints.southPositions.append(self.south_middle_x)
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
        generateEastWestStairWire = (
            self.border != Border.EASTWEST and self.border != Border.CORNER
        )

        # with a new group of ports, there will be the
        # need for a new stair-like wire for that group
        if generateEastWestStairWire and self.curr_port_group_id != port_geom.group_id:
            self.curr_port_group_id = port_geom.group_id

            if self.reserve_stair_space_bottom:
                self.reserve_stair_space_bottom = False
                lastStair = self.stair_wires_list[-1]
                lastStairWidth = lastStair.groupWires * (abs(lastStair.offset) - 1)
                self.east_middle_y += lastStairWidth

            y_offset = 0
            if port_geom.wire_direction == Direction.WEST:
                self.reserve_stair_space_bottom = True
                y_offset = port_geom.groupWires * abs(port_geom.offset) - 1

            stairWiresName = f"({port_geom.source_name} ⟶ {port_geom.dest_name})"
            stairWires = StairWires(stairWiresName)
            stairWires.generate_geometry(
                self.sm_geometry.west_ports_right_x
                + self.sm_geometry.rel_x
                + self.stair_wire_offset,
                self.east_middle_y + y_offset,
                port_geom.offset,
                port_geom.wire_direction,
                port_geom.groupWires,
                self.width,
                self.height,
            )
            self.stair_wires_list.append(stairWires)
            self.wire_constraints.add_constraints_of(stairWires)

            if port_geom.wire_direction == Direction.EAST:
                stairReservedWidth = port_geom.groupWires * (abs(port_geom.offset) - 1)
                self.east_middle_y += stairReservedWidth

        wireName = f"{port_geom.source_name} ⟶ {port_geom.dest_name}"
        wireGeom = WireGeometry(wireName)
        start = Location(
            self.sm_geometry.rel_x + port_geom.rel_x,
            self.sm_geometry.rel_y + port_geom.rel_y,
        )
        middle = Location(self.sm_geometry.rel_x + port_geom.rel_x, self.east_middle_y)
        end = Location(self.width, self.east_middle_y)
        wireGeom.add_path_loc(start)
        wireGeom.add_path_loc(middle)
        wireGeom.add_path_loc(end)
        self.wire_geom_list.append(wireGeom)
        self.wire_constraints.eastPositions.append(self.east_middle_y)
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
        generateEastWestStairWire = (
            self.border != Border.EASTWEST and self.border != Border.CORNER
        )

        # with a new group of ports, there will be the
        # need for space for the generated stair-like wire
        if generateEastWestStairWire and self.curr_port_group_id != port_geom.group_id:
            self.curr_port_group_id = port_geom.group_id

            self.west_middle_y += self.queued_adjustment_bottom
            stairReservedHeight = port_geom.groupWires * (abs(port_geom.offset) - 1)

            # depending on the direction, do the adjustment
            # now, or queue it - taking the different "bending"
            # of the stair-like wire into account.
            if port_geom.wire_direction == Direction.EAST:
                self.queued_adjustment_bottom = stairReservedHeight

            if port_geom.wire_direction == Direction.WEST:
                self.west_middle_y += stairReservedHeight
                self.queued_adjustment_bottom = 0

        wireName = f"{port_geom.source_name} ⟶ {port_geom.dest_name}"
        wireGeom = WireGeometry(wireName)
        start = Location(0, self.west_middle_y)
        middle = Location(self.sm_geometry.rel_x + port_geom.rel_x, self.west_middle_y)
        end = Location(
            self.sm_geometry.rel_x + port_geom.rel_x,
            self.sm_geometry.rel_y + port_geom.rel_y,
        )
        wireGeom.add_path_loc(start)
        wireGeom.add_path_loc(middle)
        wireGeom.add_path_loc(end)
        self.wire_geom_list.append(wireGeom)
        self.wire_constraints.westPositions.append(self.west_middle_y)
        self.west_middle_y += 1

    def total_wire_lines(self) -> int:
        """Return the total amount of lines (segments) of wires of the tiles routing."""
        total_wire_lines = 0

        for wireGeom in self.wire_geom_list:
            lines = len(wireGeom.path) - 1
            total_wire_lines += lines

        for stairWires in self.stair_wires_list:
            for wireGeom in stairWires.wireGeoms:
                lines = len(wireGeom.path) - 1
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

        for belGeometry in self.bel_geom_list:
            belGeometry.save_to_csv(writer)

        for wireGeometry in self.wire_geom_list:
            wireGeometry.save_to_csv(writer)

        for stairWires in self.stair_wires_list:
            stairWires.save_to_csv(writer)

    def __repr__(self) -> str:
        """Return string representation of the tile geometry.

        Returns
        -------
        str
            String containing the width and height of the tile
        """
        return f"{self.width, self.height}"
