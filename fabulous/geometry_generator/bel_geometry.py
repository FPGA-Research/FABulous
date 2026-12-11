"""Class for generating and managing the geometry of BELs."""

from _csv import Writer
from pathlib import Path

from fabulous.fabric_definition.bel import Bel
from fabulous.fabric_definition.define import IO
from fabulous.geometry_generator.port_geometry import PortGeometry, PortType


class BelGeometry:
    """A data structure representing the geometry of a bel.

    Dimensions, coordinates and port lists start empty; `generate_geometry`
    fills in the name, source and layout.

    Attributes
    ----------
    name : str
        Name of the bel
    src : Path
        File path of the bel HDL source file
    width : int
        Width of the bel
    height : int
        Height of the bel
    rel_x : int
        X coordinate of the bel, relative within the tile
    rel_y : int
        Y coordinate of the bel, relative within the tile
    internal_inputs : list[str]
        Internal input port names of the bel
    internal_outputs : list[str]
        Internal output port names of the bel
    external_inputs : list[str]
        External input port names of the bel
    external_outputs : list[str]
        External output port names of the bel
    internal_port_geoms : list[PortGeometry]
        List of geometries of the internal ports of the bel
    external_port_geoms : list[PortGeometry]
        List of geometries of the external ports of the bel
    """

    name: str
    src: Path
    width: int
    height: int
    rel_x: int
    rel_y: int
    internal_inputs: list[str]
    internal_outputs: list[str]
    external_inputs: list[str]
    external_outputs: list[str]
    internal_port_geoms: list[PortGeometry]
    external_port_geoms: list[PortGeometry]

    def __init__(self) -> None:
        self.width = 0
        self.height = 0
        self.rel_x = 0
        self.rel_y = 0
        self.internal_inputs = []
        self.internal_outputs = []
        self.external_inputs = []
        self.external_outputs = []
        self.internal_port_geoms = []
        self.external_port_geoms = []

    def generate_geometry(self, bel: Bel, padding: int) -> None:
        """Generate the geometry for a BEL (Basic Element).

        Creates the geometric representation of a BEL including its dimensions
        and port layout. The height is determined by the maximum number of
        ports on either side plus padding, while width is currently fixed.

        Parameters
        ----------
        bel : Bel
            The BEL object to generate the geometry for
        padding : int
            The padding space to add around the BEL
        """
        self.name = bel.name
        self.src = bel.src
        self.internal_inputs = [p.name for p in bel.input_ports]
        self.internal_outputs = [p.name for p in bel.output_ports]
        self.external_inputs = [p.name for p in bel.external_input_ports]
        self.external_outputs = [p.name for p in bel.external_output_ports]

        internal_ports_amount = len(self.internal_inputs) + len(self.internal_outputs)
        external_ports_amount = len(self.external_inputs) + len(self.external_outputs)
        max_amount_vertical_ports = max(internal_ports_amount, external_ports_amount)

        self.height = max_amount_vertical_ports + padding
        self.width = 32  # TODO: Deduce width in a meaningful way?

        self.generate_ports_geometry(bel, padding)

    def generate_ports_geometry(self, bel: Bel, padding: int) -> None:
        """Generate the geometry for all ports of the BEL.

        Creates PortGeometry objects for all internal and external input/output
        ports of the BEL. Internal ports are positioned on the left side (X=0),
        while external ports are positioned on the right side (X=width).

        Parameters
        ----------
        bel : Bel
            The BEL object containing port information
        padding : int
            The padding space to add around ports
        """
        internal_port_x = 0
        internal_port_y = padding // 2
        for port in self.internal_inputs:
            port_name = port
            port_geom = PortGeometry(
                name=port_name,
                source_name=port_name,
                dest_name=port_name,
                type=PortType.BEL,
                io_direction=IO.INPUT,
                rel_x=internal_port_x,
                rel_y=internal_port_y,
            )
            self.internal_port_geoms.append(port_geom)
            internal_port_y += 1

        for port in self.internal_outputs:
            port_name = port
            port_geom = PortGeometry(
                name=port_name,
                source_name=port_name,
                dest_name=port_name,
                type=PortType.BEL,
                io_direction=IO.OUTPUT,
                rel_x=internal_port_x,
                rel_y=internal_port_y,
            )
            self.internal_port_geoms.append(port_geom)
            internal_port_y += 1

        external_port_x = self.width
        external_port_y = padding // 2
        for port in self.external_inputs:
            port_name = port.removeprefix(bel.prefix)
            port_geom = PortGeometry(
                name=port_name,
                source_name=port_name,
                dest_name=port_name,
                type=PortType.BEL,
                io_direction=IO.INPUT,
                rel_x=external_port_x,
                rel_y=external_port_y,
            )
            self.external_port_geoms.append(port_geom)
            external_port_y += 1

        for port in self.external_outputs:
            port_name = port.removeprefix(bel.prefix)
            port_geom = PortGeometry(
                name=port_name,
                source_name=port_name,
                dest_name=port_name,
                type=PortType.BEL,
                io_direction=IO.OUTPUT,
                rel_x=external_port_x,
                rel_y=external_port_y,
            )
            self.external_port_geoms.append(port_geom)
            external_port_y += 1

    def adjust_pos(self, rel_x: int, rel_y: int) -> None:
        """Adjust the position of the BEL within its containing tile.

        Updates the relative X and Y coordinates of the BEL to position
        it correctly within the tile layout.

        Parameters
        ----------
        rel_x : int
            New relative X coordinate within the tile
        rel_y : int
            New relative Y coordinate within the tile
        """
        self.rel_x = rel_x
        self.rel_y = rel_y

    def save_to_csv(self, writer: "Writer") -> None:
        """Save BEL geometry data to CSV format.

        Writes the BEL geometry information including name, source file,
        position, dimensions, and all port geometries to a CSV file
        using the provided writer.

        Parameters
        ----------
        writer : Writer
            The CSV writer object to use for output
        """
        writer.writerows(
            [
                ["BEL"],
                ["Name"] + [self.name],
                ["Src"] + [self.src],
                ["RelX"] + [str(self.rel_x)],
                ["RelY"] + [str(self.rel_y)],
                ["Width"] + [str(self.width)],
                ["Height"] + [str(self.height)],
                [],
            ]
        )

        for port_geom in self.internal_port_geoms:
            port_geom.save_to_csv(writer)

        for port_geom in self.external_port_geoms:
            port_geom.save_to_csv(writer)
