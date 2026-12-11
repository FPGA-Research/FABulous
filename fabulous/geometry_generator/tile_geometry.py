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
    wireConstraints : WireConstraints
        Wire constraints of the tile
    neighbourConstraints : WireConstraints | None
        Wire constraints of neighbouring tiles
    neighbour_name : str | None
        Name of the tile whose constraints `neighbourConstraints` holds
    smGeometry : SmGeometry
        Geometry of the tiles switch matrix
    belGeomList : list[BelGeometry]
        List of the geometries of the tiles bels
    wireGeomList : list[WireGeometry]
        List of the geometries of the tiles wires
    stairWiresList : list[StairWires]
        List of the stair-like wires of the tile
    stairWireOffset : int
        Offset for stair wires, relative to regular wires
        Should be relatively small, to prevent generating stair wires overlapping with
        regular wires.
    currPortGroupId : int
        Current port group ID being processed
    queuedAdjustmentBottom : int
        Queued adjustment for bottom positioning
    queuedAdjustmentLeft : int
        Queued adjustment for left positioning
    reserveStairSpaceBottom : bool
        Whether to reserve space at bottom for stair wires
    reserveStairSpaceLeft : bool
        Whether to reserve space at left for stair wires
    eastMiddleY : int
        Middle Y coordinate for east side
    northMiddleX : int
        Middle X coordinate for north side
    southMiddleX : int
        Middle X coordinate for south side
    westMiddleY : int
        Middle Y coordinate for west side
    """

    name: str = ""
    width: int = 0
    height: int = 0
    border: Border = Border.NONE
    wireConstraints: WireConstraints = field(default_factory=WireConstraints)
    neighbourConstraints: WireConstraints | None = None
    neighbour_name: str | None = None
    smGeometry: SmGeometry = field(default_factory=SmGeometry)
    belGeomList: list[BelGeometry] = field(default_factory=list)
    wireGeomList: list[WireGeometry] = field(default_factory=list)
    stairWiresList: list[StairWires] = field(default_factory=list)
    stairWireOffset: int = 1
    currPortGroupId: int = 0
    queuedAdjustmentBottom: int = 0
    queuedAdjustmentLeft: int = 0
    reserveStairSpaceBottom: bool = False
    reserveStairSpaceLeft: bool = False
    eastMiddleY: int = 0
    northMiddleX: int = 0
    southMiddleX: int = 0
    westMiddleY: int = 0

    def generateGeometry(self, tile: Tile, padding: int, extra_bels: list[Bel]) -> None:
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
            belGeom = BelGeometry()
            belGeom.generateGeometry(bel, padding)
            self.belGeomList.append(belGeom)

        self.smGeometry.generateGeometry(tile, self.border, self.belGeomList, padding)

        maxBelWidth = max([belGeom.width for belGeom in self.belGeomList] + [0])
        self.width = (
            self.smGeometry.relX + self.smGeometry.width + 2 * padding + maxBelWidth
        )

        self.height = (
            self.smGeometry.relY
            + self.smGeometry.height
            + max(
                self.smGeometry.east_wires_reserved_height,
                self.smGeometry.west_wires_reserved_height,
            )
            + 2 * padding
        )

    def adjust_dimensions(
        self,
        maxWidthInColumn: int,
        maxHeightInRow: int,
        maxSmWidthInColumn: int,
        maxSmRelXInColumn: int,
    ) -> None:
        """Adjust tile dimensions to match maximum values in fabric grid.

        Normalizes the tile dimensions and switch matrix positioning to align
        with the maximum dimensions found in the same fabric column/row,
        ensuring uniform tile sizing across the fabric.

        Parameters
        ----------
        maxWidthInColumn : int
            Maximum width among tiles in the same column
        maxHeightInRow : int
            Maximum height among tiles in the same row
        maxSmWidthInColumn : int
            Maximum switch matrix width in the same column
        maxSmRelXInColumn : int
            Maximum switch matrix relative X position in the same column
        """
        self.width = maxWidthInColumn
        self.height = maxHeightInRow
        self.smGeometry.width = maxSmWidthInColumn  # TODO: needed?
        self.smGeometry.relX = maxSmRelXInColumn

        # TODO: dim.smWidth = dim.smWidth*2 if dim.smWidth*2 < maxSmWidths[j]
        # else dim.smWidth

    def adjustSmPos(self, lowestSmYInRow: int, padding: int) -> None:
        """Ajusts the position of the switch matrix.

        This is done by using the lowest Y coordinate of any switch matrix in the same
        row for reference.

        After this step is completed for all switch matrices, their southern edge will
        be on the same Y coordinate, allowing for easier inter-tile routing.
        """
        currentSmY = self.smGeometry.relY + self.smGeometry.height
        additionalOffset = lowestSmYInRow - currentSmY
        self.smGeometry.relY += additionalOffset

        self.setBelPositions(padding)

        # Bel positions are set by now, so the bel ports
        # of the switch matrix can be generated now.
        self.smGeometry.generate_bel_ports(self.belGeomList)

    def setBelPositions(self, padding: int) -> None:
        """Set BEL positions."""
        belPadding = padding // 2
        belX = self.smGeometry.relX + self.smGeometry.width + padding
        belY = self.smGeometry.relY + belPadding
        for belGeom in self.belGeomList:
            belGeom.adjustPos(belX, belY)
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
        self.generateBelWires()
        self.generateDirectWires(padding)

        # This adjustment is done to ensure that wires
        # in tiles with less/more direct north than
        # south wires (and the same with east/west)
        # align, such as in some super-tiles.
        self.northMiddleX = min(self.northMiddleX, self.southMiddleX)
        self.southMiddleX = min(self.northMiddleX, self.southMiddleX)
        self.eastMiddleY = max(self.eastMiddleY, self.westMiddleY)
        self.westMiddleY = max(self.eastMiddleY, self.westMiddleY)

        self.generateIndirectWires()

    def generateBelWires(self) -> None:
        """Generate the wires between the switch matrix and its bels."""
        for belGeom in self.belGeomList:
            belToSmDistanceX = belGeom.relX - (
                self.smGeometry.relX + self.smGeometry.width
            )

            for portGeom in belGeom.internal_port_geoms:
                wireName = f"{portGeom.source_name} ⟶ {portGeom.destName}"
                wireGeom = WireGeometry(wireName)
                start = Location(
                    portGeom.relX + belGeom.relX, portGeom.relY + belGeom.relY
                )
                end = Location(
                    portGeom.relX + belGeom.relX - belToSmDistanceX,
                    portGeom.relY + belGeom.relY,
                )
                wireGeom.addPathLoc(start)
                wireGeom.addPathLoc(end)
                self.wireGeomList.append(wireGeom)

    def generateDirectWires(self, padding: int) -> None:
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
        self.northMiddleX = self.smGeometry.relX - padding
        self.southMiddleX = self.smGeometry.relX - padding
        self.eastMiddleY = self.smGeometry.relY + self.smGeometry.height + padding
        self.westMiddleY = self.smGeometry.relY + self.smGeometry.height + padding

        alignNorthSouth = (
            self.border == Border.NORTHSOUTH and self.neighbourConstraints is not None
        )
        alignEastWest = (
            self.border == Border.EASTWEST and self.neighbourConstraints is not None
        )
        direct_wire_counts = Counter(
            portGeom.side_of_tile
            for portGeom in self.smGeometry.port_geoms
            if abs(portGeom.offset) == 1
        )
        aligned_positions: list[tuple[Side, list[int]]] = []

        if alignNorthSouth:
            wireNorthPositions = sorted(
                self.neighbourConstraints.southPositions, reverse=True
            )
            wireSouthPositions = sorted(
                self.neighbourConstraints.northPositions, reverse=True
            )
            aligned_positions += [
                (Side.NORTH, wireNorthPositions),
                (Side.SOUTH, wireSouthPositions),
            ]
            northIter = iter(wireNorthPositions)
            southIter = iter(wireSouthPositions)
            self.northMiddleX = next(northIter, self.northMiddleX)
            self.southMiddleX = next(southIter, self.southMiddleX)
        else:
            northIter = iter(())
            southIter = iter(())

        if alignEastWest:
            wireEastPositions = sorted(self.neighbourConstraints.westPositions)
            wireWestPositions = sorted(self.neighbourConstraints.eastPositions)
            aligned_positions += [
                (Side.EAST, wireEastPositions),
                (Side.WEST, wireWestPositions),
            ]
            eastIter = iter(wireEastPositions)
            westIter = iter(wireWestPositions)
            self.eastMiddleY = next(eastIter, self.eastMiddleY)
            self.westMiddleY = next(westIter, self.westMiddleY)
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

        for portGeom in self.smGeometry.port_geoms:
            if abs(portGeom.offset) != 1:
                continue
            wireName = f"{portGeom.source_name} ⟶ {portGeom.destName}"
            wireGeom = WireGeometry(wireName)

            if portGeom.side_of_tile == Side.NORTH:
                startX = self.smGeometry.relX
                startY = self.smGeometry.relY + portGeom.relY
                wireGeom.addPathLoc(Location(startX, startY))

                middleY = self.smGeometry.relY + portGeom.relY
                wireGeom.addPathLoc(Location(self.northMiddleX, middleY))

                endX = self.northMiddleX
                endY = 0
                wireGeom.addPathLoc(Location(endX, endY))
                self.wireConstraints.northPositions.append(self.northMiddleX)

                if alignNorthSouth:
                    self.northMiddleX = next(northIter, self.northMiddleX - 1)
                else:
                    self.northMiddleX -= 1

            elif portGeom.side_of_tile == Side.SOUTH:
                startX = self.smGeometry.relX
                startY = self.smGeometry.relY + portGeom.relY
                wireGeom.addPathLoc(Location(startX, startY))

                middleY = self.smGeometry.relY + portGeom.relY
                wireGeom.addPathLoc(Location(self.southMiddleX, middleY))

                endX = self.southMiddleX
                endY = self.height
                wireGeom.addPathLoc(Location(endX, endY))
                self.wireConstraints.southPositions.append(self.southMiddleX)

                if alignNorthSouth:
                    self.southMiddleX = next(southIter, self.southMiddleX - 1)
                else:
                    self.southMiddleX -= 1

            elif portGeom.side_of_tile == Side.EAST:
                startX = self.smGeometry.relX + portGeom.relX
                startY = self.smGeometry.relY + self.smGeometry.height
                wireGeom.addPathLoc(Location(startX, startY))

                middleX = self.smGeometry.relX + portGeom.relX
                wireGeom.addPathLoc(Location(middleX, self.eastMiddleY))

                endX = self.width
                endY = self.eastMiddleY
                wireGeom.addPathLoc(Location(endX, endY))
                self.wireConstraints.eastPositions.append(self.eastMiddleY)

                if alignEastWest:
                    self.eastMiddleY = next(eastIter, self.eastMiddleY + 1)
                else:
                    self.eastMiddleY += 1

            elif portGeom.side_of_tile == Side.WEST:
                startX = self.smGeometry.relX + portGeom.relX
                startY = self.smGeometry.relY + self.smGeometry.height
                wireGeom.addPathLoc(Location(startX, startY))

                middleX = self.smGeometry.relX + portGeom.relX
                wireGeom.addPathLoc(Location(middleX, self.westMiddleY))

                endX = 0
                endY = self.westMiddleY
                wireGeom.addPathLoc(Location(endX, endY))
                self.wireConstraints.westPositions.append(self.westMiddleY)

                if alignEastWest:
                    self.westMiddleY = next(westIter, self.westMiddleY + 1)
                else:
                    self.westMiddleY += 1

            else:
                raise InvalidPortType(
                    f"Port with offset 1 and no tile side! {portGeom}"
                )

            self.wireGeomList.append(wireGeom)

    def generateIndirectWires(self) -> None:
        """Generate wires to non-neighbouring tiles.

        These wires require staircase-like routing patterns to reach tiles
        that are not direct neighbors (offset >= 2). The routing varies
        by tile side and wire direction.

        Raises
        ------
        InvalidPortType
            If a port has abs(offset) > 1 but no tile side assigned.
        """
        for portGeom in self.smGeometry.port_geoms:
            if abs(portGeom.offset) < 2:
                continue

            if portGeom.side_of_tile == Side.NORTH:
                self.indirectNorthSideWire(portGeom)
            elif portGeom.side_of_tile == Side.SOUTH:
                self.indirectSouthSideWire(portGeom)
            elif portGeom.side_of_tile == Side.EAST:
                self.indirectEastSideWire(portGeom)
            elif portGeom.side_of_tile == Side.WEST:
                self.indirectWestSideWire(portGeom)
            else:
                raise InvalidPortType(
                    f"Port with abs(offset) > 1 and no tile side! {portGeom}"
                )

    def indirectNorthSideWire(self, portGeom: PortGeometry) -> None:
        """Generate indirect wires with stair-like routing.

        Creates staircase-shaped wire routing for connections that span multiple tiles
        northward. Manages stair wire generation and space reservation based on
        wire direction and grouping.

        Parameters
        ----------
        portGeom : PortGeometry
            The port geometry defining the wire characteristics
        """
        generateNorthSouthStairWire = (
            self.border != Border.NORTHSOUTH and self.border != Border.CORNER
        )

        # with a new group of ports, there will be the
        # need for a new stair-like wire for that group
        if generateNorthSouthStairWire and self.currPortGroupId != portGeom.groupId:
            self.currPortGroupId = portGeom.groupId

            if self.reserveStairSpaceLeft:
                self.reserveStairSpaceLeft = False
                lastStair = self.stairWiresList[-1]
                lastStairWidth = lastStair.groupWires * (abs(lastStair.offset) - 1)
                self.northMiddleX -= lastStairWidth

            x_offset = 0
            if portGeom.wire_direction == Direction.SOUTH:
                self.reserveStairSpaceLeft = True
                x_offset = portGeom.groupWires * abs(portGeom.offset) - 1

            stairWiresName = f"({portGeom.source_name} ⟶ {portGeom.destName})"
            stairWires = StairWires(stairWiresName)
            stairWires.generateGeometry(
                self.northMiddleX - x_offset,
                self.smGeometry.south_ports_top_y
                + self.smGeometry.relY
                - self.stairWireOffset,
                portGeom.offset,
                portGeom.wire_direction,
                portGeom.groupWires,
                self.width,
                self.height,
            )
            self.stairWiresList.append(stairWires)
            self.wireConstraints.add_constraints_of(stairWires)

            if portGeom.wire_direction == Direction.NORTH:
                stairReservedWidth = portGeom.groupWires * (abs(portGeom.offset) - 1)
                self.northMiddleX -= stairReservedWidth

        wireName = f"{portGeom.source_name} ⟶ {portGeom.destName}"
        wireGeom = WireGeometry(wireName)
        start = Location(self.northMiddleX, 0)
        middle = Location(self.northMiddleX, self.smGeometry.relY + portGeom.relY)
        end = Location(self.smGeometry.relX, self.smGeometry.relY + portGeom.relY)
        wireGeom.addPathLoc(start)
        wireGeom.addPathLoc(middle)
        wireGeom.addPathLoc(end)
        self.wireGeomList.append(wireGeom)
        self.wireConstraints.northPositions.append(self.northMiddleX)
        self.northMiddleX -= 1

    def indirectSouthSideWire(self, portGeom: PortGeometry) -> None:
        """Generate indirect wires on the south side without creating stair-like wires.

        Creates L-shaped wire routing for southward connections. Unlike north side
        wires, this method only generates the connection wires and reserves space
        for stair wires created by the north side method.

        Parameters
        ----------
        portGeom : PortGeometry
            The port geometry defining the wire characteristics
        """
        generateNorthSouthStairWire = (
            self.border != Border.NORTHSOUTH and self.border != Border.CORNER
        )

        # with a new group of ports, there will be the
        # need for space for the generated stair-like wire
        if generateNorthSouthStairWire and self.currPortGroupId != portGeom.groupId:
            self.currPortGroupId = portGeom.groupId

            self.southMiddleX -= self.queuedAdjustmentLeft
            stairReservedWidth = portGeom.groupWires * (abs(portGeom.offset) - 1)

            # depending on the direction, do the adjustment
            # now, or queue it - taking the different "bending"
            # of the stair-like wire into account.
            if portGeom.wire_direction == Direction.NORTH:
                self.queuedAdjustmentLeft = stairReservedWidth

            if portGeom.wire_direction == Direction.SOUTH:
                self.southMiddleX -= stairReservedWidth
                self.queuedAdjustmentLeft = 0

        wireName = f"{portGeom.source_name} ⟶ {portGeom.destName}"
        wireGeom = WireGeometry(wireName)
        start = Location(self.southMiddleX, self.height)
        middle = Location(self.southMiddleX, self.smGeometry.relY + portGeom.relY)
        end = Location(self.smGeometry.relX, self.smGeometry.relY + portGeom.relY)
        wireGeom.addPathLoc(start)
        wireGeom.addPathLoc(middle)
        wireGeom.addPathLoc(end)
        self.wireGeomList.append(wireGeom)
        self.wireConstraints.southPositions.append(self.southMiddleX)
        self.southMiddleX -= 1

    def indirectEastSideWire(self, portGeom: PortGeometry) -> None:
        """Generate indirect wires on the east side of the tile with stair-like routing.

        Creates staircase-shaped wire routing for connections that span multiple tiles
        eastward. Manages stair wire generation and space reservation based on
        wire direction and grouping.

        Parameters
        ----------
        portGeom : PortGeometry
            The port geometry defining the wire characteristics
        """
        generateEastWestStairWire = (
            self.border != Border.EASTWEST and self.border != Border.CORNER
        )

        # with a new group of ports, there will be the
        # need for a new stair-like wire for that group
        if generateEastWestStairWire and self.currPortGroupId != portGeom.groupId:
            self.currPortGroupId = portGeom.groupId

            if self.reserveStairSpaceBottom:
                self.reserveStairSpaceBottom = False
                lastStair = self.stairWiresList[-1]
                lastStairWidth = lastStair.groupWires * (abs(lastStair.offset) - 1)
                self.eastMiddleY += lastStairWidth

            y_offset = 0
            if portGeom.wire_direction == Direction.WEST:
                self.reserveStairSpaceBottom = True
                y_offset = portGeom.groupWires * abs(portGeom.offset) - 1

            stairWiresName = f"({portGeom.source_name} ⟶ {portGeom.destName})"
            stairWires = StairWires(stairWiresName)
            stairWires.generateGeometry(
                self.smGeometry.west_ports_right_x
                + self.smGeometry.relX
                + self.stairWireOffset,
                self.eastMiddleY + y_offset,
                portGeom.offset,
                portGeom.wire_direction,
                portGeom.groupWires,
                self.width,
                self.height,
            )
            self.stairWiresList.append(stairWires)
            self.wireConstraints.add_constraints_of(stairWires)

            if portGeom.wire_direction == Direction.EAST:
                stairReservedWidth = portGeom.groupWires * (abs(portGeom.offset) - 1)
                self.eastMiddleY += stairReservedWidth

        wireName = f"{portGeom.source_name} ⟶ {portGeom.destName}"
        wireGeom = WireGeometry(wireName)
        start = Location(
            self.smGeometry.relX + portGeom.relX, self.smGeometry.relY + portGeom.relY
        )
        middle = Location(self.smGeometry.relX + portGeom.relX, self.eastMiddleY)
        end = Location(self.width, self.eastMiddleY)
        wireGeom.addPathLoc(start)
        wireGeom.addPathLoc(middle)
        wireGeom.addPathLoc(end)
        self.wireGeomList.append(wireGeom)
        self.wireConstraints.eastPositions.append(self.eastMiddleY)
        self.eastMiddleY += 1

    def indirectWestSideWire(self, portGeom: PortGeometry) -> None:
        """Generate indirect wires on the west side without creating stair-like wires.

        Creates L-shaped wire routing for westward connections. Unlike east side
        wires, this method only generates the connection wires and reserves space
        for stair wires created by the east side method.

        Parameters
        ----------
        portGeom : PortGeometry
            The port geometry defining the wire characteristics
        """
        generateEastWestStairWire = (
            self.border != Border.EASTWEST and self.border != Border.CORNER
        )

        # with a new group of ports, there will be the
        # need for space for the generated stair-like wire
        if generateEastWestStairWire and self.currPortGroupId != portGeom.groupId:
            self.currPortGroupId = portGeom.groupId

            self.westMiddleY += self.queuedAdjustmentBottom
            stairReservedHeight = portGeom.groupWires * (abs(portGeom.offset) - 1)

            # depending on the direction, do the adjustment
            # now, or queue it - taking the different "bending"
            # of the stair-like wire into account.
            if portGeom.wire_direction == Direction.EAST:
                self.queuedAdjustmentBottom = stairReservedHeight

            if portGeom.wire_direction == Direction.WEST:
                self.westMiddleY += stairReservedHeight
                self.queuedAdjustmentBottom = 0

        wireName = f"{portGeom.source_name} ⟶ {portGeom.destName}"
        wireGeom = WireGeometry(wireName)
        start = Location(0, self.westMiddleY)
        middle = Location(self.smGeometry.relX + portGeom.relX, self.westMiddleY)
        end = Location(
            self.smGeometry.relX + portGeom.relX, self.smGeometry.relY + portGeom.relY
        )
        wireGeom.addPathLoc(start)
        wireGeom.addPathLoc(middle)
        wireGeom.addPathLoc(end)
        self.wireGeomList.append(wireGeom)
        self.wireConstraints.westPositions.append(self.westMiddleY)
        self.westMiddleY += 1

    def total_wire_lines(self) -> int:
        """Return the total amount of lines (segments) of wires of the tiles routing."""
        total_wire_lines = 0

        for wireGeom in self.wireGeomList:
            lines = len(wireGeom.path) - 1
            total_wire_lines += lines

        for stairWires in self.stairWiresList:
            for wireGeom in stairWires.wireGeoms:
                lines = len(wireGeom.path) - 1
                total_wire_lines += lines

        return total_wire_lines

    def saveToCSV(self, writer: "Writer") -> None:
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
        self.smGeometry.saveToCSV(writer)

        for belGeometry in self.belGeomList:
            belGeometry.saveToCSV(writer)

        for wireGeometry in self.wireGeomList:
            wireGeometry.saveToCSV(writer)

        for stairWires in self.stairWiresList:
            stairWires.saveToCSV(writer)

    def __repr__(self) -> str:
        """Return string representation of the tile geometry.

        Returns
        -------
        str
            String containing the width and height of the tile
        """
        return f"{self.width, self.height}"
