"""Fabric generation module for FABulous FPGA architecture.

This module generates the top-level RTL description of an FPGA fabric, handling
tile instantiation, interconnect wiring, and configuration infrastructure. The
generated fabric uses a flat description approach for easier debugging and
verification.

Key features:
- Flat fabric instantiation with direct tile-to-tile connections
- Support for both FlipFlop chain and Frame-based configuration
- External I/O port handling for BEL connections
- Supertile support for hierarchical tile organization
- Configuration data distribution and management
"""

from collections.abc import Generator

from fabulous.custom_exception import InvalidFabricDefinition
from fabulous.fabric_definition.define import (
    IO,
    USER_CLK_PREDECESSOR,
    ConfigBitMode,
    Direction,
    grid_at,
)
from fabulous.fabric_definition.fabric import Fabric, resolve_wire_pair
from fabulous.fabric_definition.supertile import SuperTile
from fabulous.fabric_definition.tile import Tile
from fabulous.fabric_generator.code_generator.code_generator import CodeGenerator
from fabulous.fabric_generator.code_generator.code_generator_VHDL import (
    VHDLCodeGenerator,
)

# (side port getter, neighbour dx, dy) for the four fabric edges. Each side's
# local INPUT ports pair with the same-side OUTPUT ports of the neighbour at the
# given offset; dy grows upward (north).
_SIDE_INPUT_CONNECTIONS = (
    (Tile.get_north_ports, 0, -1),  # north input <- south neighbour
    (Tile.get_east_ports, -1, 0),  # east input  <- west neighbour
    (Tile.get_south_ports, 0, 1),  # south input <- north neighbour
    (Tile.get_west_ports, 1, 0),  # west input  <- east neighbour
)


def iter_super_tile_anchors(
    fabric: Fabric,
) -> Generator[tuple[int, int, SuperTile], None, None]:
    """Yield `(anchor_x, anchor_y, super_tile)` for every supertile placement.

    The anchor is `SuperTile.get_anchor_tile_coords` offset by the placement
    base, the same position at which `generate_fabric` instantiates the
    supertile wrapper.

    Parameters
    ----------
    fabric : Fabric
        The fabric whose grid is scanned for supertile placements.

    Yields
    ------
    tuple[int, int, SuperTile]
        The anchor `(x, y)` and the `SuperTile` placed there.
    """
    for base_fx, base_fy, super_tile in fabric.iter_super_tile_placements():
        lx, ly = super_tile.get_anchor_tile_coords()
        yield base_fx + lx, base_fy + ly, super_tile


def generate_fabric(writer: CodeGenerator, fabric: Fabric) -> None:
    """Generate the fabric.

    This function creates a flat description of the FPGA fabric by instantiating all
    tiles and connecting them based on the provided fabric definition. It handles the
    generation of top-level I/O ports, wiring between adjacent tiles, and the
    configuration infrastructure (either Frame-based or FlipFlop chain).
    """
    # we first scan all tiles if those have IOs that have to go to top
    # the order of this scan is later maintained when instantiating the actual tiles
    # header
    fabric_name = fabric.name
    writer.add_header(fabric_name)
    writer.add_parameter_start(indent_level=1)
    writer.add_parameter(
        "MaxFramesPerCol", "integer", fabric.max_frames_per_col, indent_level=2
    )
    writer.add_parameter(
        "FrameBitsPerRow", "integer", fabric.frame_bits_per_row, indent_level=2
    )
    writer.add_parameter_end(indent_level=1)
    writer.add_port_start(indent_level=1)
    for y, row in enumerate(fabric.tile):
        for x, tile in enumerate(row):
            if tile is not None:
                for bel in tile.bels:
                    for p in bel.external_input_ports:
                        writer.add_port_scalar(
                            f"Tile_X{x}Y{y}_{p.name}", IO.INPUT, indent_level=2
                        )
                        writer.add_comment("EXTERNAL", on_new_line=False)
                    for p in bel.external_output_ports:
                        writer.add_port_scalar(
                            f"Tile_X{x}Y{y}_{p.name}", IO.OUTPUT, indent_level=2
                        )
                        writer.add_comment("EXTERNAL", on_new_line=False)

    # supertile-level BEL external ports (the BEL lives in the wrapper, not a
    # child tile); declare them at the wrapper's anchor coordinates.
    for ax, ay, super_tile in iter_super_tile_anchors(fabric):
        for bel in super_tile.bels:
            for p in bel.external_input_ports:
                writer.add_port_scalar(
                    f"Tile_X{ax}Y{ay}_{p.name}", IO.INPUT, indent_level=2
                )
                writer.add_comment("EXTERNAL", on_new_line=False)
            for p in bel.external_output_ports:
                writer.add_port_scalar(
                    f"Tile_X{ax}Y{ay}_{p.name}", IO.OUTPUT, indent_level=2
                )
                writer.add_comment("EXTERNAL", on_new_line=False)

    if fabric.config_bit_mode == ConfigBitMode.FRAME_BASED:
        writer.add_port_vector(
            "FrameData",
            IO.INPUT,
            f"(FrameBitsPerRow*{fabric.number_of_rows})-1",
            indent_level=2,
        )
        writer.add_comment("CONFIG_PORT", on_new_line=False)
        writer.add_port_vector(
            "FrameStrobe",
            IO.INPUT,
            f"(MaxFramesPerCol*{fabric.number_of_columns})-1",
            indent_level=2,
        )
        writer.add_comment("CONFIG_PORT", on_new_line=False)

    elif fabric.config_bit_mode == ConfigBitMode.FLIPFLOP_CHAIN:
        writer.add_port_scalar("CONFin", IO.INPUT, indent_level=2)
        writer.add_comment("CONFIG_PORT", on_new_line=False)
        writer.add_port_scalar("CONFout", IO.OUTPUT, indent_level=2)
        writer.add_comment("CONFIG_PORT", on_new_line=False)
        writer.add_port_scalar("CONF_CLK", IO.INPUT, indent_level=2)
        writer.add_comment("CONFIG_CLK", on_new_line=False)

    if not fabric.disable_user_clk:
        writer.add_port_scalar("UserCLK", IO.INPUT, indent_level=2)

    writer.add_port_end()
    writer.add_header_end(fabric_name)
    writer.add_design_description_start(fabric_name)
    writer.add_new_line()

    if isinstance(writer, VHDLCodeGenerator):
        # Declare a component per entity the fabric body instantiates: regular
        # tiles by their own name, supertiles by the wrapper name. Subtiles are
        # instantiated inside the wrapper, not the fabric, so they are skipped.
        # Every tile HDL lives at Tile/<name>/<name>.vhdl under the project root
        # (fabric_dir is the fabric.csv, so its parent is that root). This is
        # correct for both per-tile CSVs and the legacy inline fabric.csv, where
        # every tile_dir is the fabric.csv itself rather than a per-tile directory.
        tile_root = fabric.fabric_dir.parent / "Tile"
        for tile in fabric.tile_dic.values():
            if tile.part_of_super_tile:
                continue
            writer.add_component_declaration_for_file(
                str(tile_root / tile.name / f"{tile.name}.vhdl")
            )
        for super_tile in fabric.super_tile_dic.values():
            writer.add_component_declaration_for_file(
                str(tile_root / super_tile.name / f"{super_tile.name}.vhdl")
            )

    # VHDL signal declarations
    writer.add_comment("signal declarations", on_new_line=True, end="\n")

    if not fabric.disable_user_clk:
        for y, row in enumerate(fabric.tile):
            for x, _tile in enumerate(row):
                writer.add_connection_scalar(f"Tile_X{x}Y{y}_UserCLKo")

    writer.add_comment("configuration signal declarations", on_new_line=True, end="\n")

    if fabric.config_bit_mode == ConfigBitMode.FLIPFLOP_CHAIN:
        tile_counter = 0
        for row in fabric.tile:
            for t in row:
                if t is not None:
                    tile_counter += 1
        writer.add_connection_vector("conf_data", tile_counter)

    if fabric.config_bit_mode == ConfigBitMode.FRAME_BASED:
        # FrameData       =>     Tile_Y3_FrameData,
        # FrameStrobe      =>     Tile_X1_FrameStrobe
        # MaxFramesPerCol : integer := 20;
        # FrameBitsPerRow : integer := 32;
        for y in range(fabric.number_of_rows):
            writer.add_connection_vector(f"Row_Y{y}_FrameData", "FrameBitsPerRow -1")

        for x in range(fabric.number_of_columns):
            writer.add_connection_vector(
                f"Column_X{x}_FrameStrobe", "MaxFramesPerCol - 1"
            )

        for y in range(fabric.number_of_rows):
            for x in range(fabric.number_of_columns):
                writer.add_connection_vector(
                    f"Tile_X{x}Y{y}_FrameData_O", "FrameBitsPerRow - 1"
                )

        for y in range(fabric.number_of_rows + 1):
            for x in range(fabric.number_of_columns):
                writer.add_connection_vector(
                    f"Tile_X{x}Y{y}_FrameStrobe_O", "MaxFramesPerCol - 1"
                )

    writer.add_comment("tile-to-tile signal declarations", on_new_line=True)
    for y, row in enumerate(fabric.tile):
        for x, tile in enumerate(row):
            if tile is not None:
                seen_ports = set()
                for p in tile.ports_info:
                    wire_length = (abs(p.x_offset) + abs(p.y_offset)) * p.wire_count - 1
                    # JUMP/SJUMP ports stay inside the tile (SJUMP routes to the
                    # supertile wrapper), so they need no tile-to-tile fabric wire.
                    if p.source_name == "NULL" or p.wire_direction in (
                        Direction.JUMP,
                        Direction.SJUMP,
                    ):
                        continue
                    if p.source_name in seen_ports:
                        continue
                    seen_ports.add(p.source_name)
                    writer.add_connection_vector(
                        f"Tile_X{x}Y{y}_{p.source_name}", wire_length
                    )
    writer.add_new_line()
    # VHDL architecture body
    writer.add_logic_start()

    if fabric.config_bit_mode == ConfigBitMode.FRAME_BASED:
        for y in reversed(range(fabric.number_of_rows)):
            frame_row = fabric.number_of_rows - 1 - y
            writer.add_assign_vector(
                f"Row_Y{y}_FrameData",
                "FrameData",
                f"FrameBitsPerRow*({frame_row}+1)-1",
                f"FrameBitsPerRow*{frame_row}",
            )
        for x in range(len(fabric.tile[0])):
            writer.add_assign_vector(
                f"Column_X{x}_FrameStrobe",
                "FrameStrobe",
                f"MaxFramesPerCol*({x}+1)-1",
                f"MaxFramesPerCol*{x}",
            )

    instantiated_position = []
    chain_counter = 0
    # Tile instantiations
    for y, row in enumerate(fabric.tile):
        for x, tile in enumerate(row):
            tile_location_offset: list[tuple[int, int]] = []
            super_tile_loc = []
            super_tile = None
            if tile is None:
                continue

            if (x, y) in instantiated_position:
                continue

            # instantiate super tile when encountered
            # get all the ports of the tile. If is a super tile, we loop over the
            # tile map and find all the offset of the subtile, and all their related
            # ports.
            if tile.part_of_super_tile:
                for k, v in fabric.super_tile_dic.items():
                    if tile.name in [i.name for i in v.tiles]:
                        super_tile = fabric.super_tile_dic[k]
                        break

            # The scan lands on the anchor, not the tile_map origin; subtract
            # it to recover the placement base.
            base_x, base_y = x, y
            if super_tile:
                anchor_x, anchor_y = super_tile.get_anchor_tile_coords()
                base_x, base_y = x - anchor_x, y - anchor_y
                ports_around = super_tile.get_ports_around_tile()
                cord = [
                    (i.split(",")[0], i.split(",")[1])
                    for i in list(ports_around.keys())
                ]
                for i, j in cord:
                    tile_location_offset.append((int(i), int(j)))
                    instantiated_position.append((base_x + int(i), base_y + int(j)))
                    super_tile_loc.append((base_x + int(i), base_y + int(j)))
            else:
                tile_location_offset.append((0, 0))

            ports_pairs = []
            # use the offset to find all the related tile input, output signal
            # if is a normal tile then the offset is (0, 0)
            for i, j in tile_location_offset:
                here = fabric.tile[base_y + j][base_x + i]
                if here is None:
                    raise InvalidFabricDefinition(
                        f"Supertile containing {tile.name} at X{x}Y{y} expects a "
                        f"tile at X{base_x + i}Y{base_y + j}, but the fabric "
                        "cell is NULL."
                    )
                in_super = here.part_of_super_tile

                local_prefix = f"Tile_X{i}Y{j}_" if in_super else ""

                # input connection from north side of the south tile
                # (NORTH-direction wires entering this tile from south fabric neighbour)
                for get_side_ports, dx, dy in _SIDE_INPUT_CONNECTIONS:
                    neighbor_x, neighbor_y = base_x + i + dx, base_y + j + dy
                    if (neighbor_x, neighbor_y) in super_tile_loc:
                        continue
                    local_ports = get_side_ports(here, IO.INPUT)
                    neighbor = (
                        fabric.tile[neighbor_y][neighbor_x]
                        if 0 <= neighbor_y < len(fabric.tile)
                        and 0 <= neighbor_x < len(fabric.tile[0])
                        else None
                    )
                    if neighbor is None:
                        ports_pairs += [
                            (f"{local_prefix}{p.name}", "") for p in local_ports
                        ]
                        continue
                    # Match each input to the neighbour output of the same channel by
                    # name, as the routing model does; the tile CSVs may list the
                    # channels in a different order.
                    neighbor_outputs = {
                        p.name for p in get_side_ports(neighbor, IO.OUTPUT)
                    }
                    for p in local_ports:
                        source, _ = resolve_wire_pair(
                            fabric.common_wire_pair, p.source_name, p.destination_name
                        )
                        if source not in neighbor_outputs:
                            raise InvalidFabricDefinition(
                                f"Input {p.name} of tile {here.name} at "
                                f"X{base_x + i}Y{base_y + j} expects {source} from "
                                f"tile {neighbor.name} at X{neighbor_x}Y{neighbor_y}, "
                                "which has no such output."
                            )
                        ports_pairs.append(
                            (
                                f"{local_prefix}{p.name}",
                                f"Tile_X{neighbor_x}Y{neighbor_y}_{source}",
                            )
                        )

            # output signal name is same as the output port name
            if super_tile:
                ports_around = super_tile.get_ports_around_tile()
                for key, around in ports_around.items():
                    i, j = key.split(",")
                    for ports in around:
                        for port in ports:
                            if port.is_output and port.name != "NULL":
                                ports_pairs.append(
                                    (
                                        f"Tile_X{int(i)}Y{int(j)}_{port.name}",
                                        f"Tile_X{base_x + int(i)}Y"
                                        f"{base_y + int(j)}_{port.name}",
                                    )
                                )
            else:
                for i in tile.get_tile_output_names():
                    ports_pairs.append((i, f"Tile_X{x}Y{y}_{i}"))

            writer.add_new_line()
            writer.add_comment(
                "tile IO port will get directly connected to top-level tile module",
                on_new_line=True,
                indent_level=0,
            )
            for i, j in tile_location_offset:
                offset_tile = fabric.tile[base_y + j][base_x + i]
                if offset_tile is None:
                    raise InvalidFabricDefinition(
                        f"Supertile containing {tile.name} at X{x}Y{y} expects a "
                        f"tile at X{base_x + i}Y{base_y + j}, but the fabric "
                        "cell is NULL."
                    )
                for b in offset_tile.bels:
                    for p in b.external_input_ports + b.external_output_ports:
                        ports_pairs.append(
                            (p.name, f"Tile_X{base_x + i}Y{base_y + j}_{p.name}")
                        )

                    if not fabric.disable_user_clk:
                        for p in b.shared_port:
                            if "UserCLK" not in p[0]:
                                ports_pairs.append(("UserCLK", p[0]))

            # supertile-level BEL external ports: connect the wrapper's external
            # ports to the top-level nets declared at the anchor coordinates.
            if super_tile:
                for b in super_tile.bels:
                    for p in b.external_input_ports + b.external_output_ports:
                        ports_pairs.append((p.name, f"Tile_X{x}Y{y}_{p.name}"))

            if not fabric.disable_user_clk:
                dx, dy = USER_CLK_PREDECESSOR[fabric.user_clk_side]
                if not super_tile:
                    # for userCLK: chain from the neighbour on the entry side,
                    # or the global clock when there is none
                    px = x + dx
                    py = y + dy
                    if grid_at(fabric.tile, px, py) is not None:
                        ports_pairs.append(("UserCLK", f"Tile_X{px}Y{py}_UserCLKo"))
                    else:
                        ports_pairs.append(("UserCLK", "UserCLK"))

                    # for userCLKo
                    ports_pairs.append(("UserCLKo", f"Tile_X{x}Y{y}_UserCLKo"))
                else:
                    for i, j in tile_location_offset:
                        # prefix for super tile port
                        pre = f"Tile_X{i}Y{j}_"

                        # UserCLK signal
                        px = base_x + i + dx
                        py = base_y + j + dy
                        if grid_at(fabric.tile, px, py) is None:
                            ports_pairs.append((f"{pre}UserCLK", "UserCLK"))

                        elif (px, py) not in super_tile_loc:
                            ports_pairs.append(
                                (f"{pre}UserCLK", f"Tile_X{px}Y{py}_UserCLKo")
                            )

                        # UserCLKo signal: only a boundary port when the
                        # consumer is outside the supertile
                        sx = base_x + i - dx
                        sy = base_y + j - dy
                        if (sx, sy) not in super_tile_loc:
                            ports_pairs.append(
                                (
                                    f"{pre}UserCLKo",
                                    f"Tile_X{base_x + i}Y{base_y + j}_UserCLKo",
                                )
                            )

            if fabric.config_bit_mode == ConfigBitMode.FRAME_BASED:
                for i, j in tile_location_offset:
                    # prefix for super tile port
                    pre = ""
                    if super_tile:
                        pre = f"Tile_X{i}Y{j}_"

                    supertile_x = base_x + i
                    supertile_y = base_y + j

                    # Connect the FrameData port to the previous tiles'
                    # (to the west of it) FrameData_O signals.
                    # If the previous tile is NULL, continue the search.
                    # If all previous tiles are NULL, connect to the fabrics
                    # Row_Y{y}_FrameData signals.

                    done = False

                    # Get all x-positions to the west of this tile
                    for search_x in range(supertile_x - 1, -1, -1):
                        # Previous tile is part of the same supertile.
                        # FrameData signals are connected internally.
                        # Stop the search and be done.
                        if (search_x, supertile_y) in super_tile_loc:
                            done = True
                            break

                        # Previous tile is NULL, continue search
                        if fabric.tile[supertile_y][search_x] is None:
                            continue

                        # Found a non-NULL tile, connect FrameData
                        ports_pairs.append(
                            (
                                f"{pre}FrameData",
                                f"Tile_X{search_x}Y{supertile_y}_FrameData_O",
                            )
                        )

                        done = True
                        break

                    # No non-NULL tile was found, and tile is not part of a supertile.
                    # Connect to the fabrics Row_Y{y}_FrameData signals.
                    if not done:
                        ports_pairs.append(
                            (f"{pre}FrameData", f"Row_Y{supertile_y}_FrameData")
                        )

                    # Connecting FrameData_O is easier:
                    # Always connect FrameData_O, except the next tile
                    # (to the east of it)
                    # in the row is part of the supertile
                    # (already connected internally).
                    if (supertile_x + 1, supertile_y) not in super_tile_loc:
                        ports_pairs.append(
                            (
                                f"{pre}FrameData_O",
                                f"Tile_X{supertile_x}Y{supertile_y}_FrameData_O",
                            )
                        )

                    # Connect the FrameStrobe port to the previous tiles'
                    # (to the south of it) FrameStrobe_O signals.
                    # If the previous tile is NULL, continue the search.
                    # If all previous tiles are NULL, connect to the fabrics
                    # Column_X{x}_FrameStrobe signals.

                    done = False

                    # Get all y-positions to the south of this tile
                    # Note: the FrameStrobe signals come from the bottom of the
                    #       fabric, therefore count downwards
                    for search_y in range(supertile_y - 1, -1, -1):
                        # Previous tile is part of the same supertile.
                        # FrameStrobe signals are connected internally.
                        # Stop the search and be done.
                        if (supertile_x, search_y) in super_tile_loc:
                            done = True
                            break

                        # Previous tile is NULL, continue search
                        if fabric.tile[search_y][supertile_x] is None:
                            continue

                        # Found a non-NULL tile, connect FrameStrobe
                        ports_pairs.append(
                            (
                                f"{pre}FrameStrobe",
                                f"Tile_X{supertile_x}Y{search_y}_FrameStrobe_O",
                            )
                        )

                        done = True
                        break

                    # No non-NULL tile was found, and tile is not part of a supertile.
                    # Connect to the fabrics Column_X{x}_FrameStrobe signals.
                    if not done:
                        ports_pairs.append(
                            (
                                f"{pre}FrameStrobe",
                                f"Column_X{supertile_x}_FrameStrobe",
                            )
                        )

                    # Connecting FrameStrobe_O is easier:
                    # Always connect FrameStrobe_O, except the next tile
                    # (to the north of it)
                    # in the column is part of the supertile
                    # (already connected internally).
                    if (supertile_x, supertile_y + 1) not in super_tile_loc:
                        ports_pairs.append(
                            (
                                f"{pre}FrameStrobe_O",
                                f"Tile_X{supertile_x}Y{supertile_y}_FrameStrobe_O",
                            )
                        )

            elif fabric.config_bit_mode == ConfigBitMode.FLIPFLOP_CHAIN:
                ports_pairs.append(("CONFin", f"conf_data[{chain_counter}]"))
                ports_pairs.append(("CONFout", f"conf_data[{chain_counter + 1}]"))
                ports_pairs.append(("CONF_CLK", "CONF_CLK"))

                chain_counter += 1

            name = ""
            emulate_param_pairs = []
            if super_tile:
                name = super_tile.name
                for i, j in tile_location_offset:
                    if (base_y + j) not in (0, fabric.number_of_rows - 1):
                        emulate_param_pairs.append(
                            (
                                f"Tile_X{i}Y{j}_Emulate_Bitstream",
                                f"`Tile_X{base_x + i}Y{base_y + j}_Emulate_Bitstream",
                            )
                        )
            else:
                name = tile.name
                if y not in (0, fabric.number_of_rows - 1):
                    emulate_param_pairs.append(
                        ("Emulate_Bitstream", f"`Tile_X{x}Y{y}_Emulate_Bitstream")
                    )
            writer.add_instantiation(
                comp_name=name,
                comp_ins_name=f"Tile_X{x}Y{y}_{name}",
                ports_pairs=ports_pairs,
                emulate_param_pairs=emulate_param_pairs,
                add_keep=True,
            )

    if fabric.config_bit_mode == ConfigBitMode.FLIPFLOP_CHAIN:
        writer.add_new_line()
        writer.add_comment("FlipFlop chain endpoint tie-offs", on_new_line=True)
        # Head of the chain: fabric-level CONFin drives conf_data[0].
        writer.add_assign_scalar("conf_data[0]", "CONFin")
        # Tail of the chain: last tile's CONFout drives fabric-level CONFout.
        writer.add_assign_scalar("CONFout", f"conf_data[{chain_counter}]")

    writer.add_design_description_end()
    writer.write_to_file()
