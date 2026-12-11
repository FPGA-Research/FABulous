"""Switch matrix geometry definitions."""

from _csv import Writer
from pathlib import Path

from loguru import logger

from fabulous.fabric_definition.define import IO, Direction, Side
from fabulous.fabric_definition.port import TilePort
from fabulous.fabric_definition.tile import Tile
from fabulous.geometry_generator.bel_geometry import BelGeometry
from fabulous.geometry_generator.geometry_obj import Border, opposite_io
from fabulous.geometry_generator.port_geometry import PortGeometry, PortType


class SmGeometry:
    """A data structure representing the geometry of a Switch Matrix.

    Dimensions, coordinates and port lists start empty; `generate_geometry`
    fills in the name, the source paths and the layout.

    Attributes
    ----------
    name : str
        Name of the switch matrix
    src : Path
        File path of the switch matrix HDL source file
    csv : Path
        File path of the switch matrix CSV file
    width : int
        Width of the switch matrix
    height : int
        Height of the switch matrix
    rel_x : int
        X coordinate of the switch matrix, relative within the tile
    rel_y : int
        Y coordinate of the switch matrix, relative within the tile
    north_ports : list[TilePort]
        List of the ports of the switch matrix in north direction
    south_ports : list[TilePort]
        List of the ports of the switch matrix in south direction
    east_ports : list[TilePort]
        List of the ports of the switch matrix in east direction
    west_ports : list[TilePort]
        List of the ports of the switch matrix in west direction
    jump_ports : list[TilePort]
        List of the jump ports of the switch matrix
    port_geoms : list[PortGeometry]
        List of geometries of the ports of the switch matrix
    north_wires_reserved_width : int
        Reserved width for wires going north
    south_wires_reserved_width : int
        Reserved width for wires going south
    east_wires_reserved_height : int
        Reserved height for wires going east
    west_wires_reserved_height : int
        Reserved height for wires going west
    south_ports_top_y : int
        Top most y coord of any south port, reference for stair-wires
    west_ports_right_x : int
        Right most x coord of any west port, reference for stair-wires
    """

    name: str
    src: Path
    csv: Path
    width: int
    height: int
    rel_x: int
    rel_y: int
    north_ports: list[TilePort]
    south_ports: list[TilePort]
    east_ports: list[TilePort]
    west_ports: list[TilePort]
    jump_ports: list[TilePort]
    port_geoms: list[PortGeometry]
    north_wires_reserved_width: int
    south_wires_reserved_width: int
    east_wires_reserved_height: int
    west_wires_reserved_height: int
    south_ports_top_y: int
    west_ports_right_x: int

    def __init__(self) -> None:
        self.width = 0
        self.height = 0
        self.rel_x = 0
        self.rel_y = 0
        self.north_ports = []
        self.south_ports = []
        self.east_ports = []
        self.west_ports = []
        self.jump_ports = []
        self.port_geoms = []
        self.north_wires_reserved_width = 0
        self.south_wires_reserved_width = 0
        self.east_wires_reserved_height = 0
        self.west_wires_reserved_height = 0
        self.south_ports_top_y = 0
        self.west_ports_right_x = 0

    def preprocess_ports(self, tile_border: Border) -> None:
        """Order the ports for downstream drawing.

        Ensure that ports are ordered correctly, merge connected jump ports and augment
        ports for term tiles.
        This step augments ports in border tiles.
        This is needed, as these are not contained in the (north...west)SidePorts
        in FABulous.
        """
        # This step ensures correct ordering, this is important
        # for the wire generation step.
        self.north_ports = sorted(self.north_ports, key=lambda port: abs(port.y_offset))
        self.south_ports = sorted(self.south_ports, key=lambda port: abs(port.y_offset))
        self.east_ports = sorted(self.east_ports, key=lambda port: abs(port.x_offset))
        self.west_ports = sorted(self.west_ports, key=lambda port: abs(port.x_offset))

        # This step augments ports in border tiles.
        # This is needed, as these are not contained
        # in the (north...west)SidePorts in FABulous.
        if tile_border == Border.NORTHSOUTH or tile_border == Border.CORNER:
            augmented_south_ports = []
            for south_port in self.south_ports:
                if abs(south_port.y_offset) > 1:
                    augmented_port = TilePort(
                        name=south_port.name,
                        io_direction=south_port.io_direction,
                        width=south_port.wire_count * abs(south_port.y_offset),
                        side_of_tile=south_port.side_of_tile,
                        wire_direction=south_port.wire_direction,
                        source_name=south_port.source_name,
                        x_offset=0,
                        y_offset=1,
                        destination_name=south_port.destination_name,
                        wire_count=south_port.wire_count * abs(south_port.y_offset),
                    )
                    augmented_south_ports.append(augmented_port)
                else:
                    augmented_south_ports.append(south_port)
            self.south_ports = augmented_south_ports

            augmented_north_ports = []
            for north_port in self.north_ports:
                if abs(north_port.y_offset) > 1:
                    augmented_port = TilePort(
                        name=north_port.name,
                        io_direction=north_port.io_direction,
                        width=north_port.wire_count * abs(north_port.y_offset),
                        side_of_tile=north_port.side_of_tile,
                        wire_direction=north_port.wire_direction,
                        source_name=north_port.source_name,
                        x_offset=0,
                        y_offset=1,
                        destination_name=north_port.destination_name,
                        wire_count=north_port.wire_count * abs(north_port.y_offset),
                    )
                    augmented_north_ports.append(augmented_port)
                else:
                    augmented_north_ports.append(north_port)
            self.north_ports = augmented_north_ports

        if tile_border == Border.EASTWEST or tile_border == Border.CORNER:
            augmented_east_ports = []
            for east_port in self.east_ports:
                if abs(east_port.x_offset) > 1:
                    augmented_port = TilePort(
                        name=east_port.name,
                        io_direction=east_port.io_direction,
                        width=east_port.wire_count * abs(east_port.x_offset),
                        side_of_tile=east_port.side_of_tile,
                        wire_direction=east_port.wire_direction,
                        source_name=east_port.source_name,
                        x_offset=1,
                        y_offset=0,
                        destination_name=east_port.destination_name,
                        wire_count=east_port.wire_count * abs(east_port.x_offset),
                    )
                    augmented_east_ports.append(augmented_port)
                else:
                    augmented_east_ports.append(east_port)
            self.east_ports = augmented_east_ports

            augmented_west_ports = []
            for west_port in self.west_ports:
                if abs(west_port.x_offset) > 1:
                    augmented_port = TilePort(
                        name=west_port.name,
                        io_direction=west_port.io_direction,
                        width=west_port.wire_count * abs(west_port.x_offset),
                        side_of_tile=west_port.side_of_tile,
                        wire_direction=west_port.wire_direction,
                        source_name=west_port.source_name,
                        x_offset=1,
                        y_offset=0,
                        destination_name=west_port.destination_name,
                        wire_count=west_port.wire_count * abs(west_port.x_offset),
                    )
                    augmented_west_ports.append(augmented_port)
                else:
                    augmented_west_ports.append(west_port)
            self.west_ports = augmented_west_ports

        # This step merges connected jump ports into
        # a single port.
        merged_jump_ports = []
        port_name_map = {}
        for jump_port in self.jump_ports:
            port_name_map[jump_port.name] = jump_port

        while len(port_name_map) != 0:
            first_port_name = next(iter(port_name_map))
            first_port = port_name_map[first_port_name]

            if first_port_name != first_port.source_name:
                partner_name = first_port.source_name
            else:
                partner_name = first_port.destination_name

            if partner_name in port_name_map:
                merged_port = TilePort(
                    name=first_port_name,
                    io_direction=IO.INOUT,
                    width=first_port.wire_count,
                    side_of_tile=first_port.side_of_tile,
                    wire_direction=Direction.JUMP,
                    source_name=first_port.source_name,
                    x_offset=0,
                    y_offset=0,
                    destination_name=first_port.destination_name,
                    wire_count=first_port.wire_count,
                )
                merged_jump_ports.append(merged_port)
                del port_name_map[first_port_name]
                del port_name_map[partner_name]
            else:
                logger.info(f"No partner found for {first_port_name}")
                logger.info(f"Partner would have been {partner_name}")
                logger.info(f"Adding jump port {first_port_name} without partner")

                merged_jump_ports.append(first_port)
                del port_name_map[first_port_name]

        self.jump_ports = merged_jump_ports

    def generate_geometry(
        self,
        tile: Tile,
        tile_border: Border,
        bel_geoms: list[BelGeometry],
        padding: int,
    ) -> None:
        """Generate the geometry for a switch matrix.

        Creates the geometric representation of a switch matrix including its
        dimensions, port arrangements, and spatial relationships. Calculates
        the required space for routing wires and positions the switch matrix
        within the tile.
        the required space for routing wires and positions for the switch matrix

        Parameters
        ----------
        tile : Tile
            The tile object containing the switch matrix definition
        tile_border : Border
            The border type of the tile within the fabric
        bel_geoms : list[BelGeometry]
            List of BEL geometries within the same tile
        padding : int
            The padding space to add around the switch matrix
        """
        self.name = f"{tile.name}_switch_matrix"
        self.src = tile.tile_dir.parent.joinpath(f"{self.name}.v")
        # A switch-matrix .csv is no longer generated by default; record the real file.
        self.csv = tile.switch_matrix.matrix_file

        self.jump_ports = [
            port for port in tile.ports_info if port.wire_direction == Direction.JUMP
        ]
        self.north_ports = tile.get_north_side_ports()
        self.south_ports = tile.get_south_side_ports()
        self.east_ports = tile.get_east_side_ports()
        self.west_ports = tile.get_west_side_ports()
        self.preprocess_ports(tile_border)

        # Counting the total number of wires for each direction
        north_wires = sum([port.wire_count for port in self.north_ports])
        south_wires = sum([port.wire_count for port in self.south_ports])
        east_wires = sum([port.wire_count for port in self.east_ports])
        west_wires = sum([port.wire_count for port in self.west_ports])
        jump_wires = sum([port.wire_count for port in self.jump_ports])

        self.north_wires_reserved_width = sum(
            [abs(port.y_offset) * port.wire_count for port in self.north_ports]
        )
        self.south_wires_reserved_width = sum(
            [abs(port.y_offset) * port.wire_count for port in self.south_ports]
        )
        self.east_wires_reserved_height = sum(
            [abs(port.x_offset) * port.wire_count for port in self.east_ports]
        )
        self.west_wires_reserved_height = sum(
            [abs(port.x_offset) * port.wire_count for port in self.west_ports]
        )

        self.rel_x = (
            max(self.north_wires_reserved_width, self.south_wires_reserved_width)
            + 2 * padding
        )
        self.rel_y = padding

        # These gaps are for the stair-like wires,
        # hence they're not needed for border tiles,
        # where no stair-like wires are generated.
        if tile_border == Border.NORTHSOUTH or tile_border == Border.CORNER:
            ports_gap_west = 0
        else:
            ports_gap_west = sum(
                [
                    port.wire_count
                    for port in (self.north_ports + self.south_ports)
                    if abs(port.y_offset) > 1
                ]
            )
            ports_gap_west += padding

        if tile_border == Border.EASTWEST or tile_border == Border.CORNER:
            ports_gap_south = 0
        else:
            ports_gap_south = sum(
                [
                    port.wire_count
                    for port in (self.east_ports + self.west_ports)
                    if abs(port.x_offset) > 1
                ]
            )
            ports_gap_south += padding

        bels_height_total = sum([belGeom.height for belGeom in bel_geoms])
        bel_padding = padding // 2
        bels_padding_total = (len(bel_geoms) + 1) * bel_padding
        bels_reserved_space = bels_height_total + bels_padding_total

        self.width = (
            max(east_wires + west_wires + ports_gap_south, jump_wires) + 2 * padding
        )
        self.height = max(
            south_wires + north_wires + ports_gap_west + 2 * padding,
            bels_reserved_space,
        )
        self.generate_ports_geometry(padding)

        self.south_ports_top_y = min(
            [geom.rel_y for geom in self.port_geoms if geom.side_of_tile == Side.SOUTH]
            + [self.height]
        )
        self.west_ports_right_x = max(
            [geom.rel_x for geom in self.port_geoms if geom.side_of_tile == Side.WEST]
            + [0]
        )

    def generate_ports_geometry(self, padding: int) -> None:
        """Generate the geometry for all ports of the switch matrix.

        Creates `PortGeometry` objects for all jump, north, south, east, and west
        ports of the switch matrix. Positions each port according to its type
        and assigns appropriate coordinates and grouping information.

        Parameters
        ----------
        padding : int
            The padding space to add around ports
        """
        jump_port_x = padding
        jump_port_y = 0
        for port in self.jump_ports:
            for i in range(port.wire_count):
                port_geom = PortGeometry(
                    name=f"{port.name}{i}",
                    source_name=f"{port.source_name}{i}",
                    dest_name=f"{port.destination_name}{i}",
                    type=PortType.JUMP,
                    io_direction=port.io_direction,
                    rel_x=jump_port_x,
                    rel_y=jump_port_y,
                )
                self.port_geoms.append(port_geom)
                jump_port_x += 1

        north_port_x = 0
        north_port_y = padding
        for port in self.north_ports:
            for i in range(port.wire_count):
                port_geom = PortGeometry(
                    name=f"{port.name}{i}",
                    source_name=f"{port.source_name}{i}",
                    dest_name=f"{port.destination_name}{i}",
                    type=PortType.SWITCH_MATRIX,
                    io_direction=port.io_direction,
                    rel_x=north_port_x,
                    rel_y=north_port_y,
                    side_of_tile=port.side_of_tile,
                    offset=port.y_offset,
                    wire_direction=port.wire_direction,
                    group_id=PortGeometry.next_id,
                    group_wires=port.wire_count,
                )

                self.port_geoms.append(port_geom)
                north_port_y += 1
            PortGeometry.next_id += 1

        south_port_x = 0
        south_port_y = self.height - padding
        for port in self.south_ports:
            for i in range(port.wire_count):
                port_geom = PortGeometry(
                    name=f"{port.name}{i}",
                    source_name=f"{port.source_name}{i}",
                    dest_name=f"{port.destination_name}{i}",
                    type=PortType.SWITCH_MATRIX,
                    io_direction=port.io_direction,
                    rel_x=south_port_x,
                    rel_y=south_port_y,
                    side_of_tile=port.side_of_tile,
                    offset=port.y_offset,
                    wire_direction=port.wire_direction,
                    group_id=PortGeometry.next_id,
                    group_wires=port.wire_count,
                )

                self.port_geoms.append(port_geom)
                south_port_y -= 1
            PortGeometry.next_id += 1

        east_port_x = self.width - padding
        east_port_y = self.height
        for port in self.east_ports:
            for i in range(port.wire_count):
                port_geom = PortGeometry(
                    name=f"{port.name}{i}",
                    source_name=f"{port.source_name}{i}",
                    dest_name=f"{port.destination_name}{i}",
                    type=PortType.SWITCH_MATRIX,
                    io_direction=port.io_direction,
                    rel_x=east_port_x,
                    rel_y=east_port_y,
                    side_of_tile=port.side_of_tile,
                    offset=port.x_offset,
                    wire_direction=port.wire_direction,
                    group_id=PortGeometry.next_id,
                    group_wires=port.wire_count,
                )

                self.port_geoms.append(port_geom)
                east_port_x -= 1
            PortGeometry.next_id += 1

        west_port_x = padding
        west_port_y = self.height
        for port in self.west_ports:
            for i in range(port.wire_count):
                port_geom = PortGeometry(
                    name=f"{port.name}{i}",
                    source_name=f"{port.source_name}{i}",
                    dest_name=f"{port.destination_name}{i}",
                    type=PortType.SWITCH_MATRIX,
                    io_direction=port.io_direction,
                    rel_x=west_port_x,
                    rel_y=west_port_y,
                    side_of_tile=port.side_of_tile,
                    offset=port.x_offset,
                    wire_direction=port.wire_direction,
                    group_id=PortGeometry.next_id,
                    group_wires=port.wire_count,
                )

                self.port_geoms.append(port_geom)
                west_port_x += 1
            PortGeometry.next_id += 1

    def generate_bel_ports(self, bel_geom_list: list[BelGeometry]) -> None:
        """Generate port geometries for BEL connections to the switch matrix.

        Creates `PortGeometry` objects for connecting BEL internal ports to the
        switch matrix. These ports facilitate routing between BELs and the
        switch matrix interconnect network.

        Parameters
        ----------
        bel_geom_list : list[BelGeometry]
            List of BEL geometries to connect to the switch matrix
        """
        for bel_geom in bel_geom_list:
            for bel_port_geom in bel_geom.internal_port_geoms:
                port_x = self.width
                port_y = bel_geom.rel_y - self.rel_y + bel_port_geom.rel_y

                port_geom = PortGeometry(
                    name=bel_port_geom.name,
                    source_name=bel_port_geom.source_name,
                    dest_name=bel_port_geom.dest_name,
                    type=PortType.SWITCH_MATRIX,
                    io_direction=opposite_io(bel_port_geom.io_direction),
                    rel_x=port_x,
                    rel_y=port_y,
                )
                self.port_geoms.append(port_geom)

    def save_to_csv(self, writer: "Writer") -> None:
        """Save switch matrix geometry data to CSV format.

        Writes the switch matrix geometry information including name, source
        and CSV file paths, position, dimensions, and all port geometries
        to a CSV file using the provided writer.

        Parameters
        ----------
        writer : Writer
            The CSV `writer` object to use for output
        """
        writer.writerows(
            [
                ["SWITCH_MATRIX"],
                ["Name"] + [self.name],
                ["Src"] + [self.src],
                ["Csv"] + [self.csv],
                ["RelX"] + [str(self.rel_x)],
                ["RelY"] + [str(self.rel_y)],
                ["Width"] + [str(self.width)],
                ["Height"] + [str(self.height)],
                [],
            ]
        )

        for port_geom in self.port_geoms:
            port_geom.save_to_csv(writer)
