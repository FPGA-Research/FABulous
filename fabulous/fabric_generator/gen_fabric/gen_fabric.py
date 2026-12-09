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
    ConfigBitMode,
    Direction,
    grid_at,
    user_clk_predecessor,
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
# given offset. dy counts north steps, so multiply it by `fabric.north_step` to
# get a grid index under either origin.
_SIDE_INPUT_CONNECTIONS = (
    (Tile.getNorthPorts, 0, -1),  # north input <- south neighbour
    (Tile.getEastPorts, -1, 0),  # east input  <- west neighbour
    (Tile.getSouthPorts, 0, 1),  # south input <- north neighbour
    (Tile.getWestPorts, 1, 0),  # west input  <- east neighbour
)


def iter_super_tile_anchors(
    fabric: Fabric,
) -> Generator[tuple[int, int, SuperTile], None, None]:
    """Yield `(anchor_x, anchor_y, superTile)` for every supertile placement.

    The anchor is `SuperTile.get_anchor_tile_coords` offset by the placement
    base, the same position at which `generateFabric` instantiates the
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
    for base_fx, base_fy, superTile in fabric.iter_super_tile_placements():
        lx, ly = superTile.get_anchor_tile_coords()
        yield base_fx + lx, base_fy + ly, superTile


def generateFabric(writer: CodeGenerator, fabric: Fabric) -> None:
    """Generate the fabric.

    This function creates a flat description of the FPGA fabric by instantiating all
    tiles and connecting them based on the provided fabric definition. It handles the
    generation of top-level I/O ports, wiring between adjacent tiles, and the
    configuration infrastructure (either Frame-based or FlipFlop chain).
    """
    # we first scan all tiles if those have IOs that have to go to top
    # the order of this scan is later maintained when instantiating the actual tiles
    # header
    fabricName = fabric.name
    writer.addHeader(fabricName)
    writer.addParameterStart(indent_level=1)
    writer.addParameter(
        "MaxFramesPerCol", "integer", fabric.maxFramesPerCol, indentLevel=2
    )
    writer.addParameter(
        "FrameBitsPerRow", "integer", fabric.frameBitsPerRow, indentLevel=2
    )
    writer.addParameterEnd(indent_level=1)
    writer.addPortStart(indent_level=1)
    for y, row in enumerate(fabric.tile):
        for x, tile in enumerate(row):
            if tile is not None:
                for bel in tile.bels:
                    for p in bel.external_input_ports:
                        writer.addPortScalar(
                            f"Tile_X{x}Y{y}_{p.name}", IO.INPUT, indentLevel=2
                        )
                        writer.addComment("EXTERNAL", onNewLine=False)
                    for p in bel.external_output_ports:
                        writer.addPortScalar(
                            f"Tile_X{x}Y{y}_{p.name}", IO.OUTPUT, indentLevel=2
                        )
                        writer.addComment("EXTERNAL", onNewLine=False)

    # supertile-level BEL external ports (the BEL lives in the wrapper, not a
    # child tile); declare them at the wrapper's anchor coordinates.
    for ax, ay, superTile in iter_super_tile_anchors(fabric):
        for bel in superTile.bels:
            for p in bel.external_input_ports:
                writer.addPortScalar(
                    f"Tile_X{ax}Y{ay}_{p.name}", IO.INPUT, indentLevel=2
                )
                writer.addComment("EXTERNAL", onNewLine=False)
            for p in bel.external_output_ports:
                writer.addPortScalar(
                    f"Tile_X{ax}Y{ay}_{p.name}", IO.OUTPUT, indentLevel=2
                )
                writer.addComment("EXTERNAL", onNewLine=False)

    if fabric.configBitMode == ConfigBitMode.FRAME_BASED:
        writer.addPortVector(
            "FrameData",
            IO.INPUT,
            f"(FrameBitsPerRow*{fabric.numberOfRows})-1",
            indentLevel=2,
        )
        writer.addComment("CONFIG_PORT", onNewLine=False)
        writer.addPortVector(
            "FrameStrobe",
            IO.INPUT,
            f"(MaxFramesPerCol*{fabric.numberOfColumns})-1",
            indentLevel=2,
        )
        writer.addComment("CONFIG_PORT", onNewLine=False)

    elif fabric.configBitMode == ConfigBitMode.FLIPFLOP_CHAIN:
        writer.addPortScalar("CONFin", IO.INPUT, indentLevel=2)
        writer.addComment("CONFIG_PORT", onNewLine=False)
        writer.addPortScalar("CONFout", IO.OUTPUT, indentLevel=2)
        writer.addComment("CONFIG_PORT", onNewLine=False)
        writer.addPortScalar("CONF_CLK", IO.INPUT, indentLevel=2)
        writer.addComment("CONFIG_CLK", onNewLine=False)

    if not fabric.disableUserCLK:
        writer.addPortScalar("UserCLK", IO.INPUT, indentLevel=2)

    writer.addPortEnd()
    writer.addHeaderEnd(fabricName)
    writer.addDesignDescriptionStart(fabricName)
    writer.addNewLine()

    if isinstance(writer, VHDLCodeGenerator):
        # Declare a component per entity the fabric body instantiates: regular
        # tiles by their own name, supertiles by the wrapper name. Subtiles are
        # instantiated inside the wrapper, not the fabric, so they are skipped.
        # Every tile HDL lives at Tile/<name>/<name>.vhdl under the project root
        # (fabric_dir is the fabric.csv, so its parent is that root). This is
        # correct for both per-tile CSVs and the legacy inline fabric.csv, where
        # every tileDir is the fabric.csv itself rather than a per-tile directory.
        tileRoot = fabric.fabric_dir.parent / "Tile"
        for tile in fabric.tileDic.values():
            if tile.partOfSuperTile:
                continue
            writer.addComponentDeclarationForFile(
                str(tileRoot / tile.name / f"{tile.name}.vhdl")
            )
        for superTile in fabric.super_tile_dic.values():
            writer.addComponentDeclarationForFile(
                str(tileRoot / superTile.name / f"{superTile.name}.vhdl")
            )

    # VHDL signal declarations
    writer.addComment("signal declarations", onNewLine=True, end="\n")

    if not fabric.disableUserCLK:
        for y, row in enumerate(fabric.tile):
            for x, _tile in enumerate(row):
                writer.addConnectionScalar(f"Tile_X{x}Y{y}_UserCLKo")

    writer.addComment("configuration signal declarations", onNewLine=True, end="\n")

    if fabric.configBitMode == ConfigBitMode.FLIPFLOP_CHAIN:
        tileCounter = 0
        for row in fabric.tile:
            for t in row:
                if t is not None:
                    tileCounter += 1
        writer.addConnectionVector("conf_data", tileCounter)

    if fabric.configBitMode == ConfigBitMode.FRAME_BASED:
        # FrameData       =>     Tile_Y3_FrameData,
        # FrameStrobe      =>     Tile_X1_FrameStrobe
        # MaxFramesPerCol : integer := 20;
        # FrameBitsPerRow : integer := 32;
        for y in range(fabric.numberOfRows):
            writer.addConnectionVector(f"Row_Y{y}_FrameData", "FrameBitsPerRow -1")

        for x in range(fabric.numberOfColumns):
            writer.addConnectionVector(
                f"Column_X{x}_FrameStrobe", "MaxFramesPerCol - 1"
            )

        for y in range(fabric.numberOfRows):
            for x in range(fabric.numberOfColumns):
                writer.addConnectionVector(
                    f"Tile_X{x}Y{y}_FrameData_O", "FrameBitsPerRow - 1"
                )

        for y in range(fabric.numberOfRows + 1):
            for x in range(fabric.numberOfColumns):
                writer.addConnectionVector(
                    f"Tile_X{x}Y{y}_FrameStrobe_O", "MaxFramesPerCol - 1"
                )

    writer.addComment("tile-to-tile signal declarations", onNewLine=True)
    for y, row in enumerate(fabric.tile):
        for x, tile in enumerate(row):
            if tile is not None:
                seenPorts = set()
                for p in tile.ports_info:
                    wireLength = (abs(p.x_offset) + abs(p.y_offset)) * p.wire_count - 1
                    # JUMP/SJUMP ports stay inside the tile (SJUMP routes to the
                    # supertile wrapper), so they need no tile-to-tile fabric wire.
                    if p.source_name == "NULL" or p.wire_direction in (
                        Direction.JUMP,
                        Direction.SJUMP,
                    ):
                        continue
                    if p.source_name in seenPorts:
                        continue
                    seenPorts.add(p.source_name)
                    writer.addConnectionVector(
                        f"Tile_X{x}Y{y}_{p.source_name}", wireLength
                    )
    writer.addNewLine()
    # VHDL architecture body
    writer.addLogicStart()

    if fabric.configBitMode == ConfigBitMode.FRAME_BASED:
        for north_index, y in enumerate(fabric.rows_north_first):
            writer.add_assign_vector(
                f"Row_Y{y}_FrameData",
                "FrameData",
                f"FrameBitsPerRow*({north_index}+1)-1",
                f"FrameBitsPerRow*{north_index}",
            )
        for x in range(len(fabric.tile[0])):
            writer.add_assign_vector(
                f"Column_X{x}_FrameStrobe",
                "FrameStrobe",
                f"MaxFramesPerCol*({x}+1)-1",
                f"MaxFramesPerCol*{x}",
            )

    instantiatedPosition = []
    chain_counter = 0
    # Tile instantiations
    for y, row in enumerate(fabric.tile):
        for x, tile in enumerate(row):
            tileLocationOffset: list[tuple[int, int]] = []
            superTileLoc = []
            superTile = None
            if tile is None:
                continue

            if (x, y) in instantiatedPosition:
                continue

            # instantiate super tile when encountered
            # get all the ports of the tile. If is a super tile, we loop over the
            # tile map and find all the offset of the subtile, and all their related
            # ports.
            if tile.partOfSuperTile:
                for k, v in fabric.super_tile_dic.items():
                    if tile.name in [i.name for i in v.tiles]:
                        superTile = fabric.super_tile_dic[k]
                        break

            # The scan lands on the anchor, not the tileMap origin; subtract
            # it to recover the placement base.
            base_x, base_y = x, y
            if superTile:
                anchor_x, anchor_y = superTile.get_anchor_tile_coords()
                base_x, base_y = x - anchor_x, y - anchor_y
                ports_around = superTile.get_ports_around_tile()
                cord = [
                    (i.split(",")[0], i.split(",")[1])
                    for i in list(ports_around.keys())
                ]
                for i, j in cord:
                    tileLocationOffset.append((int(i), int(j)))
                    instantiatedPosition.append((base_x + int(i), base_y + int(j)))
                    superTileLoc.append((base_x + int(i), base_y + int(j)))
            else:
                tileLocationOffset.append((0, 0))

            portsPairs = []
            # use the offset to find all the related tile input, output signal
            # if is a normal tile then the offset is (0, 0)
            for i, j in tileLocationOffset:
                here = fabric.tile[base_y + j][base_x + i]
                if here is None:
                    raise InvalidFabricDefinition(
                        f"Supertile containing {tile.name} at X{x}Y{y} expects a "
                        f"tile at X{base_x + i}Y{base_y + j}, but the fabric "
                        "cell is NULL."
                    )
                in_super = here.partOfSuperTile

                local_prefix = f"Tile_X{i}Y{j}_" if in_super else ""

                # input connection from north side of the south tile
                # (NORTH-direction wires entering this tile from south fabric neighbour)
                for get_side_ports, dx, dy in _SIDE_INPUT_CONNECTIONS:
                    neighbor_x = base_x + i + dx
                    neighbor_y = base_y + j + dy * fabric.north_step
                    if (neighbor_x, neighbor_y) in superTileLoc:
                        continue
                    local_ports = get_side_ports(here, IO.INPUT)
                    neighbor = (
                        fabric.tile[neighbor_y][neighbor_x]
                        if 0 <= neighbor_y < len(fabric.tile)
                        and 0 <= neighbor_x < len(fabric.tile[0])
                        else None
                    )
                    if neighbor is None:
                        portsPairs += [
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
                        portsPairs.append(
                            (
                                f"{local_prefix}{p.name}",
                                f"Tile_X{neighbor_x}Y{neighbor_y}_{source}",
                            )
                        )

            # output signal name is same as the output port name
            if superTile:
                ports_around = superTile.get_ports_around_tile()
                for key, around in ports_around.items():
                    i, j = key.split(",")
                    for ports in around:
                        for port in ports:
                            if port.is_output and port.name != "NULL":
                                portsPairs.append(
                                    (
                                        f"Tile_X{int(i)}Y{int(j)}_{port.name}",
                                        f"Tile_X{base_x + int(i)}Y"
                                        f"{base_y + int(j)}_{port.name}",
                                    )
                                )
            else:
                for i in tile.getTileOutputNames():
                    portsPairs.append((i, f"Tile_X{x}Y{y}_{i}"))

            writer.addNewLine()
            writer.addComment(
                "tile IO port will get directly connected to top-level tile module",
                onNewLine=True,
                indentLevel=0,
            )
            for i, j in tileLocationOffset:
                offset_tile = fabric.tile[base_y + j][base_x + i]
                if offset_tile is None:
                    raise InvalidFabricDefinition(
                        f"Supertile containing {tile.name} at X{x}Y{y} expects a "
                        f"tile at X{base_x + i}Y{base_y + j}, but the fabric "
                        "cell is NULL."
                    )
                for b in offset_tile.bels:
                    for p in b.external_input_ports + b.external_output_ports:
                        portsPairs.append(
                            (p.name, f"Tile_X{base_x + i}Y{base_y + j}_{p.name}")
                        )

                    if not fabric.disableUserCLK:
                        for p in b.shared_port:
                            if "UserCLK" not in p[0]:
                                portsPairs.append(("UserCLK", p[0]))

            # supertile-level BEL external ports: connect the wrapper's external
            # ports to the top-level nets declared at the anchor coordinates.
            if superTile:
                for b in superTile.bels:
                    for p in b.external_input_ports + b.external_output_ports:
                        portsPairs.append((p.name, f"Tile_X{x}Y{y}_{p.name}"))

            if not fabric.disableUserCLK:
                dx, dy = user_clk_predecessor(
                    fabric.userCLKSide, north_step=fabric.north_step
                )
                if not superTile:
                    # for userCLK: chain from the neighbour on the entry side,
                    # or the global clock when there is none
                    px = x + dx
                    py = y + dy
                    if grid_at(fabric.tile, px, py) is not None:
                        portsPairs.append(("UserCLK", f"Tile_X{px}Y{py}_UserCLKo"))
                    else:
                        portsPairs.append(("UserCLK", "UserCLK"))

                    # for userCLKo
                    portsPairs.append(("UserCLKo", f"Tile_X{x}Y{y}_UserCLKo"))
                else:
                    for i, j in tileLocationOffset:
                        # prefix for super tile port
                        pre = f"Tile_X{i}Y{j}_"

                        # UserCLK signal
                        px = base_x + i + dx
                        py = base_y + j + dy
                        if grid_at(fabric.tile, px, py) is None:
                            portsPairs.append((f"{pre}UserCLK", "UserCLK"))

                        elif (px, py) not in superTileLoc:
                            portsPairs.append(
                                (f"{pre}UserCLK", f"Tile_X{px}Y{py}_UserCLKo")
                            )

                        # UserCLKo signal: only a boundary port when the
                        # consumer is outside the supertile
                        sx = base_x + i - dx
                        sy = base_y + j - dy
                        if (sx, sy) not in superTileLoc:
                            portsPairs.append(
                                (
                                    f"{pre}UserCLKo",
                                    f"Tile_X{base_x + i}Y{base_y + j}_UserCLKo",
                                )
                            )

            if fabric.configBitMode == ConfigBitMode.FRAME_BASED:
                for i, j in tileLocationOffset:
                    # prefix for super tile port
                    pre = ""
                    if superTile:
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
                        if (search_x, supertile_y) in superTileLoc:
                            done = True
                            break

                        # Previous tile is NULL, continue search
                        if fabric.tile[supertile_y][search_x] is None:
                            continue

                        # Found a non-NULL tile, connect FrameData
                        portsPairs.append(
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
                        portsPairs.append(
                            (f"{pre}FrameData", f"Row_Y{supertile_y}_FrameData")
                        )

                    # Connecting FrameData_O is easier:
                    # Always connect FrameData_O, except the next tile
                    # (to the east of it)
                    # in the row is part of the supertile
                    # (already connected internally).
                    if (supertile_x + 1, supertile_y) not in superTileLoc:
                        portsPairs.append(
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

                    # Get all y-positions to the south of this tile, nearest
                    # first. The FrameStrobe signals come from the south edge.
                    towards_south = (
                        range(supertile_y - 1, -1, -1)
                        if fabric.north_step == 1
                        else range(supertile_y + 1, fabric.numberOfRows)
                    )
                    for search_y in towards_south:
                        # Previous tile is part of the same supertile.
                        # FrameStrobe signals are connected internally.
                        # Stop the search and be done.
                        if (supertile_x, search_y) in superTileLoc:
                            done = True
                            break

                        # Previous tile is NULL, continue search
                        if fabric.tile[search_y][supertile_x] is None:
                            continue

                        # Found a non-NULL tile, connect FrameStrobe
                        portsPairs.append(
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
                        portsPairs.append(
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
                    north_y = supertile_y + fabric.north_step
                    if (supertile_x, north_y) not in superTileLoc:
                        portsPairs.append(
                            (
                                f"{pre}FrameStrobe_O",
                                f"Tile_X{supertile_x}Y{supertile_y}_FrameStrobe_O",
                            )
                        )

            elif fabric.configBitMode == ConfigBitMode.FLIPFLOP_CHAIN:
                portsPairs.append(("CONFin", f"conf_data[{chain_counter}]"))
                portsPairs.append(("CONFout", f"conf_data[{chain_counter + 1}]"))
                portsPairs.append(("CONF_CLK", "CONF_CLK"))

                chain_counter += 1

            name = ""
            emulateParamPairs = []
            if superTile:
                name = superTile.name
                for i, j in tileLocationOffset:
                    if (base_y + j) not in (0, fabric.numberOfRows - 1):
                        emulateParamPairs.append(
                            (
                                f"Tile_X{i}Y{j}_Emulate_Bitstream",
                                f"`Tile_X{base_x + i}Y{base_y + j}_Emulate_Bitstream",
                            )
                        )
            else:
                name = tile.name
                if y not in (0, fabric.numberOfRows - 1):
                    emulateParamPairs.append(
                        ("Emulate_Bitstream", f"`Tile_X{x}Y{y}_Emulate_Bitstream")
                    )
            writer.addInstantiation(
                compName=name,
                compInsName=f"Tile_X{x}Y{y}_{name}",
                portsPairs=portsPairs,
                emulate_param_pairs=emulateParamPairs,
                add_keep=True,
            )

    if fabric.configBitMode == ConfigBitMode.FLIPFLOP_CHAIN:
        writer.addNewLine()
        writer.addComment("FlipFlop chain endpoint tie-offs", onNewLine=True)
        # Head of the chain: fabric-level CONFin drives conf_data[0].
        writer.add_assign_scalar("conf_data[0]", "CONFin")
        # Tail of the chain: last tile's CONFout drives fabric-level CONFout.
        writer.add_assign_scalar("CONFout", f"conf_data[{chain_counter}]")

    writer.addDesignDescriptionEnd()
    writer.writeToFile()
