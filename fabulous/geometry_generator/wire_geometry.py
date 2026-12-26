"""Wire geometry classes for FABulous FPGA routing structures.

This module provides classes for representing wire geometries within FPGA tiles,
including simple wires and complex stair-like wire structures for multi-tile routing. It
supports CSV serialization for integration with geometry files.
"""

from _csv import Writer

from fabulous.custom_exception import InvalidPortTypeError
from fabulous.fabric_definition.fabric import Direction
from fabulous.geometry_generator.geometry_obj import Location


class WireGeometry:
    """A data structure representing the geometry of a wire within a tile.

    Attributes
    ----------
    name : str
        Name of the wire
    path : list[Location]
        Path of the wire

    Parameters
    ----------
    name : str
        Name of the wire
    """

    name: str
    path: list[Location]

    def __init__(self, name: str) -> None:
        self.name = name
        self.path = []

    def add_path_loc(self, path_loc: Location) -> None:
        """Add a location point to the wire path.

        Parameters
        ----------
        path_loc : Location
            The location point to add to the wire path
        """
        self.path.append(path_loc)

    def save_to_csv(self, writer: "Writer") -> None:
        """Save wire geometry data to CSV format.

        Writes the wire name and all path points with their coordinates
        to a CSV file using the provided writer.

        Parameters
        ----------
        writer : Writer
            The CSV writer object to use for output
        """
        writer.writerows([["WIRE"], ["Name"] + [self.name]])
        for path_point in self.path:
            writer.writerows(
                [["RelX"] + [str(path_point.x)], ["RelY"] + [str(path_point.y)]]
            )
        writer.writerow([])


class StairWires:
    """A data structure representing a stair-like collection of wires.

    Parameters
    ----------
    name : str
        The name of the stair wire structure

    Attributes
    ----------
    name : str
        Name of the structure
    ref_x : int
        Reference point x coord of the stair structure
    ref_y : int
        Reference point y coord of the stair structure
    offset : int
        Offset of the wires
    direction : Direction
        Direction of the wires
    group_wires : int
        Amount of wires of a single "strand"
    tile_width : int
        Width of the tile containing the wires
    tile_height : int
        Height of the tile containing the wires
    wire_geoms : list[WireGeometry]
        List of the wires geometries

    Notes
    -----
    The (refX, refY) point refers to the following location(s) of the
    stair-like structure:

        |        @   @   @                  @@  @@  @@
        |        @   @   @                  @@  @@  @@
        |        @   @   @                  @@  @@  @@
        |        @   @   @                  @@  @@  @@
        |        @   @   @                  @@  @@  @@
        |        @   @   @@@@@@@@     @@@@@@@@  @@  @@
        |        @   @         @@     @         @@  @@
        |        @   @@@@@@@.  @@     @   @@@@@@@@  @@
        |        @         @.  @@     @   @@        @@
        |    --> @@@@@@.@  @.  @@     @   @. .@@@@@@@@  <-- (refX, refY)
        |              .@  @.  @@     @   @. .@
        |              .@  @.  @@     @   @. .@
        |              .@  @.  @@     @   @. .@
        |              .@  @.  @@     @   @. .@
        |              .@  @@  @@     @   @. .@

    Depending on the orientation of the structure, rotate right by 90° to get
    the image for the corresponding left-right stair-like wire structure.
    The right stair-like structure represents a north stair; the left one
    represents a south stair (these being the directions of the wires).
    """

    name: str
    ref_x: int
    ref_y: int
    offset: int
    direction: Direction
    group_wires: int
    tile_width: int
    tile_height: int
    wire_geoms: list[WireGeometry]

    def __init__(self, name: str) -> None:
        self.name = name
        self.ref_x = 0
        self.ref_y = 0
        self.offset = 0
        self.group_wires = 0
        self.tile_width = 0
        self.tile_height = 0
        self.wire_geoms = []

    def generate_geometry(
        self,
        ref_x: int,
        ref_y: int,
        offset: int,
        direction: Direction,
        group_wires: int,
        tile_width: int,
        tile_height: int,
    ) -> None:
        """Generate the stair wire geometry based on parameters and direction.

        Creates the complete stair-like wire structure by calling the appropriate
        directional generation method based on the specified direction.

        Parameters
        ----------
        ref_x : int
            Reference X coordinate for the stair structure
        ref_y : int
            Reference Y coordinate for the stair structure
        offset : int
            Wire offset distance
        direction : Direction
            Direction of the wire routing (NORTH, SOUTH, EAST, or WEST)
        group_wires : int
            Number of wires in each group or strand
        tile_width : int
            Width of the containing tile
        tile_height : int
            Height of the containing tile

        Raises
        ------
        InvalidPortTypeError
            If the direction is invalid for stair wires.
        """
        self.ref_x = ref_x
        self.ref_y = ref_y
        self.offset = offset
        self.direction = direction
        self.group_wires = group_wires
        self.tile_width = tile_width
        self.tile_height = tile_height

        if self.direction == Direction.NORTH:
            self.generate_north_stair_wires()
        elif self.direction == Direction.SOUTH:
            self.generate_south_stair_wires()
        elif self.direction == Direction.EAST:
            self.generate_east_stair_wires()
        elif self.direction == Direction.WEST:
            self.generate_west_stair_wires()
        else:
            raise InvalidPortTypeError(
                f"Invalid direction {self.direction} for stair wires!"
            )

    def generate_north_stair_wires(self) -> None:
        """Generate stair-like wires for north direction routing.

        Creates a series of L-shaped wire segments that form a stair-like pattern for
        routing connections northward across multiple tiles. Each wire starts at the
        bottom edge, goes to a stair step, then continues to the top edge.
        """
        total_wires = self.group_wires * (abs(self.offset) - 1)
        ref_x = self.ref_x
        ref_y = self.ref_y

        for i in range(total_wires):
            wire_geom = WireGeometry(f"{self.name} #{i}")
            start = Location(ref_x, 0)
            next_to_start = Location(ref_x, ref_y)
            next_to_end = Location(ref_x - self.group_wires, ref_y)
            end = Location(ref_x - self.group_wires, self.tile_height)

            wire_geom.add_path_loc(start)
            wire_geom.add_path_loc(next_to_start)
            wire_geom.add_path_loc(next_to_end)
            wire_geom.add_path_loc(end)
            self.wire_geoms.append(wire_geom)

            ref_x -= 1
            ref_y -= 1

    def generate_south_stair_wires(self) -> None:
        """Generate stair-like wires for south direction routing.

        Creates a series of L-shaped wire segments that form a stair-like pattern for
        routing connections southward across multiple tiles. Each wire starts at the
        bottom edge, goes to a stair step, then continues to the top edge.
        """
        total_wires = self.group_wires * (abs(self.offset) - 1)
        ref_x = self.ref_x
        ref_y = self.ref_y

        for i in range(total_wires):
            wire_geom = WireGeometry(f"{self.name} #{i}")
            start = Location(ref_x, 0)
            next_to_start = Location(ref_x, ref_y)
            next_to_end = Location(ref_x + self.group_wires, ref_y)
            end = Location(ref_x + self.group_wires, self.tile_height)

            wire_geom.add_path_loc(start)
            wire_geom.add_path_loc(next_to_start)
            wire_geom.add_path_loc(next_to_end)
            wire_geom.add_path_loc(end)
            self.wire_geoms.append(wire_geom)

            ref_x += 1
            ref_y -= 1

    def generate_east_stair_wires(self) -> None:
        """Generate stair-like wires for east direction routing.

        Creates a series of L-shaped wire segments that form a stair-like pattern for
        routing connections eastward across multiple tiles. Each wire starts at the
        right edge, goes to a stair step, then continues to the left edge.
        """
        total_wires = self.group_wires * (abs(self.offset) - 1)
        ref_x = self.ref_x
        ref_y = self.ref_y

        for i in range(total_wires):
            wire_geom = WireGeometry(f"{self.name} #{i}")
            start = Location(self.tile_width, ref_y)
            next_to_start = Location(ref_x, ref_y)
            next_to_end = Location(ref_x, ref_y + self.group_wires)
            end = Location(0, ref_y + self.group_wires)

            wire_geom.add_path_loc(start)
            wire_geom.add_path_loc(next_to_start)
            wire_geom.add_path_loc(next_to_end)
            wire_geom.add_path_loc(end)
            self.wire_geoms.append(wire_geom)

            ref_x += 1
            ref_y += 1

    def generate_west_stair_wires(self) -> None:
        """Generate stair-like wires for west direction routing.

        Creates a series of L-shaped wire segments that form a stair-like pattern for
        routing connections westward across multiple tiles. Each wire starts at the
        right edge, goes to a stair step, then continues to the left edge.
        """
        total_wires = self.group_wires * (abs(self.offset) - 1)
        ref_x = self.ref_x
        ref_y = self.ref_y

        for i in range(total_wires):
            wire_geom = WireGeometry(f"{self.name} #{i}")
            start = Location(self.tile_width, ref_y)
            next_to_start = Location(ref_x, ref_y)
            next_to_end = Location(ref_x, ref_y - self.group_wires)
            end = Location(0, ref_y - self.group_wires)

            wire_geom.add_path_loc(start)
            wire_geom.add_path_loc(next_to_start)
            wire_geom.add_path_loc(next_to_end)
            wire_geom.add_path_loc(end)
            self.wire_geoms.append(wire_geom)

            ref_x += 1
            ref_y -= 1

    def save_to_csv(self, writer: "Writer") -> None:
        """Save all stair wire geometries to CSV format.

        Writes all individual wire geometries in the stair structure
        to a CSV file using the provided writer.

        Parameters
        ----------
        writer : Writer
            The CSV writer object to use for output
        """
        for wire_geom in self.wire_geoms:
            wire_geom.save_to_csv(writer)


class WireConstraints:
    """Store information on where wires arrive at the border of a tile.

    Attributes
    ----------
    north_positions : list[int]
        Positions where wires arrive at the north border
    south_positions : list[int]
        Positions where wires arrive at the south border
    east_positions : list[int]
        Positions where wires arrive at the east border
    west_positions : list[int]
        Positions where wires arrive at the west border
    """

    north_positions: list[int]
    south_positions: list[int]
    east_positions: list[int]
    west_positions: list[int]

    def __init__(self) -> None:
        self.north_positions = []
        self.south_positions = []
        self.east_positions = []
        self.west_positions = []

    def add_constraints_of(self, stair_wires: StairWires) -> None:
        """Add constraints from a stair wires structure.

        Parameters
        ----------
        stair_wires : StairWires
            The stair wires structure to extract constraints from
        """
        total_wires = stair_wires.group_wires * (abs(stair_wires.offset) - 1)

        if stair_wires.direction == Direction.NORTH:
            ref_x = stair_wires.ref_x

            for _i in range(total_wires):
                self.north_positions.append(ref_x)
                self.south_positions.append(ref_x - stair_wires.group_wires)
                ref_x -= 1

        if stair_wires.direction == Direction.SOUTH:
            ref_x = stair_wires.ref_x

            for _i in range(total_wires):
                self.north_positions.append(ref_x)
                self.south_positions.append(ref_x + stair_wires.group_wires)
                ref_x += 1

        if stair_wires.direction == Direction.EAST:
            ref_y = stair_wires.ref_y

            for _i in range(total_wires):
                self.east_positions.append(ref_y)
                self.west_positions.append(ref_y + stair_wires.group_wires)
                ref_y += 1

        if stair_wires.direction == Direction.WEST:
            ref_y = stair_wires.ref_y

            for _i in range(total_wires):
                self.east_positions.append(ref_y)
                self.west_positions.append(ref_y - stair_wires.group_wires)
                ref_y -= 1
