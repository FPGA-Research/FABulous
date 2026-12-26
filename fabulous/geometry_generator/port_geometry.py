"""Port geometry definitions."""

from _csv import Writer
from dataclasses import dataclass
from enum import Enum

from fabulous.fabric_definition.define import IO, Direction, Side


class PortType(Enum):
    """Enumeration for different types of ports in the fabric geometry.

    Defines the various categories of ports that can exist within the fabric:
    - SWITCH_MATRIX: Ports connected to switch matrices
    - JUMP: Jump ports for long-distance connections
    - BEL: Ports connected to Basic Elements of Logic
    """

    SWITCH_MATRIX = "PORT"
    JUMP = "JUMP_PORT"
    BEL = "BEL_PORT"


@dataclass
class PortGeometry:
    """A data structure representing the geometry of a Port.

    Attributes
    ----------
    name : str
        Name of the port
    source_name : str
        Name of the port source
    dest_name : str
        Name of the port destination
    type : PortType
        Type of the port
    io_direction : IO
        IO direction of the port.
    rel_x : int
        X coordinate of the port, relative to its parent (bel, switch matrix).
    rel_y : int
        Y coordinate of the port, relative to its parent (bel, switch matrix).
    side_of_tile : Side
        Side of the tile the port's wire is on.
    offset : int
        Offset to the connected port.
    wire_direction : Direction
        Direction of the ports wire; `Direction.JUMP` for ports that have no
        cardinal direction, matching `TilePort.wire_direction`.
    group_id : int
        ID of the port group.
    group_wires : int
        Number of wires in the port group.
    next_id : int
        ID of the next port in the group.
    """

    name: str
    source_name: str
    dest_name: str
    type: PortType
    io_direction: IO
    rel_x: int
    rel_y: int
    side_of_tile: Side = Side.ANY
    offset: int = 0
    wire_direction: Direction = Direction.JUMP
    group_id: int = 0
    group_wires: int = 0
    next_id: int = 1

    def save_to_csv(self, writer: "Writer") -> None:
        """Save port geometry data to CSV format.

        Writes the port geometry information including type, name,
        source/destination connections, I/O direction, and relative
        position to a CSV file using the provided writer.

        Parameters
        ----------
        writer : Writer
            The CSV `writer` object to use for output
        """
        writer.writerows(
            [
                [self.type.value],
                ["Name"] + [self.name],
                ["Source"] + [self.source_name],
                ["Dest"] + [self.dest_name],
                ["IO"] + [self.io_direction.value],
                ["RelX"] + [str(self.rel_x)],
                ["RelY"] + [str(self.rel_y)],
                [],
            ]
        )
