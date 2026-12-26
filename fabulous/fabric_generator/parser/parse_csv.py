"""Contains functions for parsing CSV files related to the fabric definition."""

import re
from copy import deepcopy
from pathlib import Path

from loguru import logger

from fabulous.custom_exception import (
    InvalidFabricDefinitionError,
    InvalidFabricParameterError,
    InvalidFileTypeError,
    InvalidPortTypeError,
    InvalidSupertileDefinitionError,
    InvalidSwitchMatrixDefinitionError,
    InvalidTileDefinitionError,
)
from fabulous.fabric_definition.bel import Bel
from fabulous.fabric_definition.configmem import ConfigMem, empty_config_mem
from fabulous.fabric_definition.define import (
    DEFAULT_CONFIG_BIT_MODE,
    DEFAULT_DISABLE_USER_CLK,
    DEFAULT_MULTI_CLK_DOMAINS,
    DEFAULT_MULTIPLEXER_STYLE,
    DEFAULT_PACKAGE,
    DEFAULT_SUPER_TILE_ENABLE,
    DEFAULT_SWITCH_MATRIX_DELAY,
    DEFAULT_USER_CLK_SIDE,
    FRAME_BITS_PER_ROW,
    IO,
    MAX_FRAMES_PER_COL,
    SWITCH_MATRIX_CONSTANTS,
    ConfigBitMode,
    Direction,
    MultiplexerStyle,
    Side,
)
from fabulous.fabric_definition.fabric import Fabric
from fabulous.fabric_definition.gen_io import GenIO
from fabulous.fabric_definition.port import NULL_PORT_NAME, TilePort
from fabulous.fabric_definition.supertile import SuperTile, super_tile_directory
from fabulous.fabric_definition.switch_matrix import SwitchMatrix
from fabulous.fabric_definition.tile import Tile, tile_directory
from fabulous.fabric_generator.gen_fabric.fabric_automation import (
    add_bels_to_prim,
    generate_switch_matrix_list,
)
from fabulous.fabric_generator.parser.parse_hdl import parse_bel_file
from fabulous.fabulous_settings import get_context

# fabric.csv `UserCLKDirection` value -> side the clock enters each tile.
USER_CLK_DIRECTIONS: dict[str, Side] = {
    "S2N": Side.SOUTH,
    "N2S": Side.NORTH,
    "W2E": Side.WEST,
    "E2W": Side.EAST,
}


def parse_port_line(line: str) -> tuple[list[TilePort], tuple[str, str] | None]:
    """Parse a single line of the port configuration from the CSV file.

    Parameters
    ----------
    line : str
        CSV line containing port configuration data.

    Raises
    ------
    InvalidPortTypeError
        If the port definition is invalid.

    Returns
    -------
    tuple[list[TilePort], tuple[str, str] | None]
        A tuple containing a list of parsed ports and an optional common wire pair.
    """
    fields: list[str] = line.split(",")
    port_type = fields[0]

    try:
        wire_direction = Direction[port_type]
    except KeyError:
        raise InvalidPortTypeError(f"Unknown port type: {port_type}") from None

    if len(fields) < 6:
        raise InvalidPortTypeError(
            f"Invalid port definition line {line!r}: port type {port_type!r} "
            "requires 6 comma-separated fields (DIRECTION, source_name, "
            "x_offset, y_offset, destination_name, wire_count), "
            f"got {len(fields)}."
        )

    source_name = fields[1]
    x_offset = int(fields[2])
    y_offset = int(fields[3])
    destination_name = fields[4]
    wire_count = int(fields[5])

    # The trailing digits are read back as that index. A name that ends in a
    # digit is ambiguous once expanded.
    for wire_name in (source_name, destination_name):
        if wire_name != NULL_PORT_NAME and wire_name[-1:].isdigit():
            raise InvalidPortTypeError(
                f"Wire name '{wire_name}' ends in a digit, which is ambiguous: "
                "wire expansion appends the index as a trailing digit, so a name "
                "ending in a digit cannot be distinguished from an indexed wire. "
                "Rename the wire so it does not end in a digit."
            )

    ports: list[TilePort] = []
    common_wire_pair: tuple[str, str] | None

    if wire_direction in (
        Direction.NORTH,
        Direction.EAST,
        Direction.SOUTH,
        Direction.WEST,
    ):
        # Output port (source side)
        ports.append(
            TilePort(
                name=source_name,
                io_direction=IO.OUTPUT,
                width=wire_count,
                side_of_tile=Side[port_type],
                wire_direction=wire_direction,
                source_name=source_name,
                x_offset=x_offset,
                y_offset=y_offset,
                destination_name=destination_name,
                wire_count=wire_count,
            )
        )

        # Input port (destination side)
        ports.append(
            TilePort(
                name=destination_name,
                io_direction=IO.INPUT,
                width=wire_count,
                side_of_tile=Side[port_type].opposite,
                wire_direction=wire_direction,
                source_name=source_name,
                x_offset=x_offset,
                y_offset=y_offset,
                destination_name=destination_name,
                wire_count=wire_count,
            )
        )
        common_wire_pair = (f"{source_name}", f"{destination_name}")

    elif wire_direction is Direction.JUMP:
        # Output port
        ports.append(
            TilePort(
                name=source_name,
                io_direction=IO.OUTPUT,
                width=wire_count,
                side_of_tile=Side.ANY,
                wire_direction=Direction.JUMP,
                source_name=source_name,
                x_offset=x_offset,
                y_offset=y_offset,
                destination_name=destination_name,
                wire_count=wire_count,
            )
        )
        # Input port
        ports.append(
            TilePort(
                name=destination_name,
                io_direction=IO.INPUT,
                width=wire_count,
                side_of_tile=Side.ANY,
                wire_direction=Direction.JUMP,
                source_name=source_name,
                x_offset=x_offset,
                y_offset=y_offset,
                destination_name=destination_name,
                wire_count=wire_count,
            )
        )
        common_wire_pair = None

    elif wire_direction is Direction.SJUMP:
        # SJUMP,source,0,0,NULL,n  -> OUTPUT: signal exits tile toward supertile SM
        # SJUMP,NULL,0,0,dest,n    -> INPUT: signal enters tile from supertile SM
        # An SJUMP line is one-way: exactly one of source/destination must be NULL.
        if (source_name == NULL_PORT_NAME) == (destination_name == NULL_PORT_NAME):
            raise InvalidPortTypeError(
                f"Invalid SJUMP line '{line.strip()}': exactly one of source and "
                "destination must be NULL (use 'SJUMP,src,0,0,NULL,n' for an output "
                "or 'SJUMP,NULL,0,0,dst,n' for an input)."
            )
        # SJUMP wires terminate at the supertile switch matrix and carry no
        # spatial offset; a nonzero offset is a definition error, not silently 0.
        if x_offset != 0 or y_offset != 0:
            raise InvalidPortTypeError(
                f"Invalid SJUMP line '{line.strip()}': X/Y offset must be 0,0 "
                f"(got {x_offset},{y_offset})."
            )

        if source_name != NULL_PORT_NAME:
            ports.append(
                TilePort(
                    name=source_name,
                    io_direction=IO.OUTPUT,
                    width=wire_count,
                    side_of_tile=Side.ANY,
                    wire_direction=Direction.SJUMP,
                    source_name=source_name,
                    x_offset=0,
                    y_offset=0,
                    destination_name=NULL_PORT_NAME,
                    wire_count=wire_count,
                )
            )
        if destination_name != NULL_PORT_NAME:
            ports.append(
                TilePort(
                    name=destination_name,
                    io_direction=IO.INPUT,
                    width=wire_count,
                    side_of_tile=Side.ANY,
                    wire_direction=Direction.SJUMP,
                    source_name=NULL_PORT_NAME,
                    x_offset=0,
                    y_offset=0,
                    destination_name=destination_name,
                    wire_count=wire_count,
                )
            )
        common_wire_pair = None

    else:
        raise InvalidPortTypeError(f"Unknown port type: {port_type}")
    return (ports, common_wire_pair)


def _read_config_mem(
    memory: ConfigMem,
    *,
    config_bit_mode: ConfigBitMode,
    frame_bits_per_row: int,
    max_frames_per_col: int,
) -> ConfigMem:
    """Read the mapping at `memory.source`, if the fabric has one.

    A frame-based holder with no file yet gets an empty memory on the fabric's
    grid, for `gen_config_mem` to fill. A FLIPFLOP_CHAIN holder keeps `memory`
    unchanged, so a stale file from a frame-based run is not read.

    Parameters
    ----------
    memory : ConfigMem
        The memory naming the file, as the parser built it.
    config_bit_mode : ConfigBitMode
        How the fabric holds its configuration.
    frame_bits_per_row : int
        The fabric's `FrameBitsPerRow`, the width every frame must have.
    max_frames_per_col : int
        The fabric's `MaxFramesPerCol`, the number of frames the grid holds.

    Returns
    -------
    ConfigMem
        The mapping from the file, or an empty one.
    """
    if config_bit_mode is not ConfigBitMode.FRAME_BASED:
        return memory
    if not memory.source.is_file():
        return ConfigMem.default(
            0,
            frame_bits_per_row=frame_bits_per_row,
            max_frames_per_col=max_frames_per_col,
            source=memory.source,
        )
    return ConfigMem.from_csv(
        memory.source,
        frame_bits_per_row=frame_bits_per_row,
        max_frames_per_col=max_frames_per_col,
    )


def parse_tiles_csv(
    file_name: Path,
    preserve_list_order: bool = False,
    *,
    generate_matrix_list: bool = False,
) -> tuple[list[Tile], list[tuple[str, str]]]:
    """Parse a CSV tile configuration file and returns all tile objects.

    Parameters
    ----------
    file_name : Path
        The path to the CSV file.
    preserve_list_order : bool
        Passed to each tile's switch matrix so a `.list` keeps its file order
        (MSB-first) instead of the canonical dest-column order. Defaults to False.
    generate_matrix_list : bool
        (Over)write each tile's switch matrix `.list` file from its BELs before
        reading it. Only the explicit generation commands pass True; loading a
        fabric never regenerates a list file. Defaults to False.

    Returns
    -------
    tuple[list[Tile], list[tuple[str, str]]]
        A tuple containing a list of Tile objects and a list of common wire pairs.

    Raises
    ------
    ValueError
        If CARRY port prefix is not a string
    FileExistsError
        If the input does not exist.
    InvalidFileTypeError
        If the input file is not a CSV file.
    InvalidTileDefinitionError
        If the tile definition is invalid.
    InvalidPortTypeError
        If port type is invalid.
    """
    logger.info(f"Reading tile configuration: {file_name}")

    if file_name.suffix != ".csv":
        raise InvalidFileTypeError("File must be a CSV file.")

    if not file_name.exists():
        raise FileExistsError(f"File {file_name} does not exist.")

    file_path_parent = file_name.parent

    with file_name.open() as f:
        file = f.read()
        file = re.sub(r"#.*", "", file)

    tiles_data = re.findall(r"TILE(.*?)EndTILE", file, re.MULTILINE | re.DOTALL)

    new_tiles = []
    common_wire_pairs = []
    proj_dir = get_context().proj_dir

    # Parse each tile config
    for t in tiles_data:
        t = t.split("\n")
        tile_name = t[0].split(",")[1].strip()
        if file_path_parent.name != tile_name:
            logger.warning(
                f"Tile name '{tile_name}' does not match folder name "
                f"'{file_path_parent.name}' in {file_name}."
            )
        ports: list[TilePort] = []
        bels: list[Bel] = []
        matrix_dir: Path | None = None
        config_mem_csv: Path | None = None
        gen_ios: list[GenIO] = []
        with_user_clk = False
        tile_carry: dict[str, dict[IO, str]] = {}
        local_shared_ports: dict[str, list[TilePort]] = {}

        for item in t:
            temp: list[str] = item.split(",")
            temp = [i.strip() for i in temp]
            if not temp or temp[0] == "":
                continue
            if temp[0] in Direction:
                port, common_wire_pair = parse_port_line(item)
                # The 7th column (CARRY/SHARED_ option) is optional.
                option = temp[6] if len(temp) > 6 else ""
                if "CARRY" in option:
                    # For prefix after carry
                    carry_prefix = re.search(r'CARRY="([^"]+)"', option)
                    if not carry_prefix:
                        if "=" in option and '"' not in option:
                            # Crude check if its defined as string string notation
                            logger.error(
                                "CARRY port prefix has to be a string for ",
                                f"{option}.",
                            )
                            raise ValueError
                        logger.info(
                            "CARRY port without prefix,"
                            "using default prefix FABulous_default"
                        )
                        carry_prefix = "FABulous_default"
                    else:
                        carry_prefix = carry_prefix.group(1)

                    if carry_prefix not in tile_carry:
                        tile_carry[carry_prefix] = {}
                        tile_carry[carry_prefix][IO.OUTPUT] = f"{temp[1]}0"
                        tile_carry[carry_prefix][IO.INPUT] = f"{temp[4]}0"
                    else:
                        raise InvalidPortTypeError(
                            "There is already a carrychain "
                            f"with the prefix {carry_prefix}"
                        )
                if "SHARED_" in option:
                    if "JUMP" not in temp[0]:
                        raise InvalidTileDefinitionError(
                            "LOCAL SHARED_ Ports can only be used with JUMP ports."
                        )
                    local_shared = option.split("_")[1]
                    if local_shared == "":
                        raise InvalidTileDefinitionError("SHARED_ cannot be empty.")
                    if local_shared not in ["RESET", "ENABLE"]:
                        raise InvalidTileDefinitionError(
                            f"LOCAL SHARED_ port {local_shared} is not supported. "
                            "Only SHARED_RESET and SHARED_ENABLE are supported."
                        )
                    if local_shared not in local_shared_ports:
                        local_shared_ports[local_shared] = port
                    else:
                        raise InvalidTileDefinitionError(
                            f"LOCAL SHARED_ port {local_shared} already exists."
                        )

                ports.extend(port)
                if common_wire_pair:
                    common_wire_pairs.append(common_wire_pair)

            elif temp[0] == "BEL":
                bel_file_path = file_path_parent.joinpath(temp[1])
                bel_prefix = temp[2] if len(temp) > 2 else ""
                if bel_prefix == "ADD_AS_CUSTOM_PRIM":
                    bel_prefix = ""
                if (
                    temp[1].endswith(".vhdl")
                    or temp[1].endswith(".v")
                    or temp[1].endswith(".sv")
                ):
                    bels.append(parse_bel_file(bel_file_path, bel_prefix))
                else:
                    raise InvalidFileTypeError(
                        f"File {bel_file_path} is not a .vhdl, .v, or .sv file. "
                        "Please check the BEL file."
                    )

                if "ADD_AS_CUSTOM_PRIM" in temp[2:]:
                    prims_file = proj_dir.joinpath("user_design/custom_prims.v")
                    logger.info(f"Adding bels to custom prims file: {prims_file}")
                    add_bels_to_prim(prims_file, [bels[-1]])

            elif temp[0] == "GEN_IO":
                config_bit = 0
                config_access = False
                inverted = False
                clocked = False
                clocked_comb = False
                clocked_mux = False
                pins = int(temp[1])
                if pins <= 0:
                    raise InvalidTileDefinitionError(
                        f"GEN_IO pins must be greater than 0, but is {pins}"
                    )  # Additional params can be added
                for param in temp[4:]:
                    param = param.strip()
                    param = param.upper()

                    if param == "CONFIGACCESS":
                        if temp[2] != "OUTPUT":
                            raise InvalidTileDefinitionError(
                                "CONFIGACCESS GEN_IO can only be used with OUTPUT, "
                                f"but is {temp[2]}"
                            )
                        config_access = True
                        config_bit = int(temp[1])
                    elif param == "INVERTED":
                        inverted = True
                    elif param == "CLOCKED":
                        clocked = True
                    elif param == "CLOCKED_COMB":
                        clocked_comb = True
                    elif param == "CLOCKED_MUX":
                        clocked_mux = True
                        config_bit = int(temp[1])
                    elif param == "":
                        continue
                    else:
                        raise InvalidTileDefinitionError(
                            f"Unknown parameter {param} in GEN_IO. "
                            "Valid parameters are CONFIGACCESS, INVERTED, CLOCKED, "
                            "CLOCKED_COMB, CLOCKED_MUX."
                        )

                    if config_access and (clocked or clocked_comb or clocked_mux):
                        raise InvalidTileDefinitionError(
                            "CONFIGACCESS GEN_IO can not be clocked"
                        )
                    if sum([clocked, clocked_comb, clocked_mux]) > 1:
                        raise InvalidTileDefinitionError(
                            "CLOCKED, CLOCKED_COMB or CLOCKED_MUX can not be combined "
                            "for one GEN_IO"
                        )

                if temp[3] not in (gio.prefix for gio in gen_ios):
                    gen_ios.append(
                        GenIO(
                            temp[3],
                            int(temp[1]),
                            IO[temp[2]],
                            config_bit,
                            config_access,
                            inverted,
                            clocked,
                            clocked_comb,
                            clocked_mux,
                        )
                    )
                else:
                    raise InvalidTileDefinitionError(
                        f"GEN_IO with prefix {temp[3]} already exists in tile "
                        f"{tile_name}."
                    )
            elif temp[0] == "MATRIX":
                if "GENERATE" in temp:
                    raise InvalidTileDefinitionError(
                        f"MATRIX,GENERATE in tile {tile_name} is no longer supported. "
                        "Point MATRIX at a switch matrix file, e.g. "
                        f"MATRIX,./{tile_name}_switch_matrix.list, and generate it "
                        "with generate_switch_matrix_list."
                    )
                matrix_dir = file_name.parent.joinpath(temp[1]).absolute()

            elif temp[0] == "CONFIGMEM":
                config_mem_csv = file_name.parent.joinpath(temp[1]).absolute()

            elif temp[0] == "INCLUDE":
                p = file_name.parent.joinpath(temp[1])
                if not p.exists():
                    raise InvalidTileDefinitionError(
                        f"Cannot find {str(p)} in tile {tile_name}"
                    )
                with p.open() as f:
                    i_file = f.read()
                    i_file = re.sub(r"#.*", "", i_file)
                for line in i_file.split("\n"):
                    line_item = line.split(",")
                    if not line_item[0]:
                        continue

                    port, common_wire_pair = parse_port_line(line)
                    ports.extend(port)
                    if common_wire_pair:
                        common_wire_pairs.append(common_wire_pair)

            else:
                raise InvalidTileDefinitionError(
                    f"Unknown tile description {temp[0]} in tile {tile_name}. "
                    f"Valid descriptions are {', '.join(d.value for d in Direction)}, "
                    "BEL, GEN_IO, MATRIX, CONFIGMEM, and INCLUDE."
                )

        with_user_clk = any(bel.with_user_clk for bel in bels)

        if matrix_dir is None:
            raise InvalidTileDefinitionError(
                f"Tile {tile_name!r} has no MATRIX line; a switch matrix "
                "(.csv/.list) or hand-written HDL file is required."
            )

        if generate_matrix_list:
            if matrix_dir.suffix != ".list":
                raise InvalidTileDefinitionError(
                    f"Tile {tile_name} has the switch matrix {matrix_dir}; only a "
                    ".list file can be generated."
                )
            # The generated list only routes BEL ports, so SJUMP wiring would
            # be lost; a generated supertile's subtiles come from its split.
            if any(p.wire_direction is Direction.SJUMP for p in ports):
                raise InvalidTileDefinitionError(
                    f"Tile {tile_name} has SJUMP ports, which a generated switch "
                    "matrix list cannot route. Edit its list by hand, or for a "
                    "generated supertile, regenerate it with "
                    "generate_custom_tile_config."
                )
            logger.info(f"Generating switch matrix list {matrix_dir}")
            generate_switch_matrix_list(
                tile_name, bels, matrix_dir, tile_carry, local_shared_ports
            )

        switch_matrix = SwitchMatrix.from_file(
            matrix_dir,
            tile_name,
            ports=ports,
            bels=bels,
            preserve_list_order=preserve_list_order,
        )
        if config_mem_csv is None:
            config_mem_csv = (
                tile_directory(tile_name, file_name, switch_matrix.matrix_file)
                / f"{tile_name}_ConfigMem.csv"
            )

        new_tiles.append(
            Tile(
                name=tile_name,
                ports=ports,
                bels=bels,
                tile_dir=file_name,
                switch_matrix=switch_matrix,
                config_mem=empty_config_mem(config_mem_csv),
                gen_ios=gen_ios,
                user_clk=with_user_clk,
            )
        )

    return (new_tiles, common_wire_pairs)


def validate_super_tile_matrix(
    super_tile: SuperTile,
    connections: dict[str, list[str]],
    matrix_path: Path,
) -> None:
    """Check that a supertile switch matrix only references known names.

    Every mux output (sink) must be a BEL input or a child-tile INPUT SJUMP wire,
    and every mux input (source) must be a BEL output, a child-tile OUTPUT SJUMP
    wire, or a switch-matrix constant. An unknown name is almost always a typo and
    would otherwise emit RTL referencing an undeclared signal.

    Parameters
    ----------
    super_tile : SuperTile
        The supertile whose ports and BELs define the legal names.
    connections : dict[str, list[str]]
        Parsed matrix, mapping each sink (destination) to its sources.
    matrix_path : Path
        Path to the matrix file, used in the error message.

    Raises
    ------
    InvalidSwitchMatrixDefinitionError
        If any sink or source is not a known port, BEL pin, or constant.
    """
    valid_sources, valid_sinks = super_tile.get_matrix_port_names()
    valid_sources |= set(SWITCH_MATRIX_CONSTANTS)

    unknown_sinks = sorted(s for s in connections if s not in valid_sinks)
    unknown_sources = sorted(
        {src for sources in connections.values() for src in sources} - valid_sources
    )

    if unknown_sinks or unknown_sources:
        raise InvalidSwitchMatrixDefinitionError(
            f"Supertile '{super_tile.name}' switch matrix {matrix_path} references "
            f"undefined names: sinks={unknown_sinks}, sources={unknown_sources}.\n"
            "Sinks must be BEL inputs or child-tile INPUT SJUMP wires; sources "
            "must be BEL outputs, child-tile OUTPUT SJUMP wires, or a constant.\n"
            f"Available sinks: {sorted(valid_sinks)}\n"
            f"Available sources: {sorted(valid_sources)}"
        )


def parse_supertiles_csv(file_name: Path, tile_dic: dict[str, Tile]) -> list[SuperTile]:
    """Parse a CSV supertile configuration file and returns all SuperTile objects.

    Parameters
    ----------
    file_name : Path
        The path to the CSV file.
    tile_dic : dict[str, Tile]
        Dict of tiles.

    Raises
    ------
    InvalidFileTypeError
        If the input file is not a CSV file.
    FileNotFoundError
        If the input does not exist.
    InvalidSupertileDefinitionError
        If the supertile definition is invalid.

    Returns
    -------
    list[SuperTile]
        List of SuperTile objects.
    """
    logger.info(f"Reading supertile configuration: {file_name}")

    if not file_name.suffix == ".csv":
        raise InvalidFileTypeError("File must be a csv file.")

    if not file_name.exists():
        raise FileNotFoundError(f"File {file_name} does not exist.")

    file_path = file_name.parent

    with file_name.open() as f:
        file = f.read()
        file = re.sub(r"#.*", "", file)

    super_tiles_data = re.findall(
        r"SuperTILE(.*?)EndSuperTILE", file, re.MULTILINE | re.DOTALL
    )

    new_supertiles = []

    # Parse each supertile config
    for t in super_tiles_data:
        description = t.split("\n")
        name = description[0].split(",")[1]
        tile_map = []
        tiles = []
        bels = []
        with_user_clk = False
        master_set = False
        master_coords: tuple[int, int] | None = None
        matrix_line_path: Path | None = None
        for i in description[1:-1]:
            line = i.split(",")
            line = [i for i in line if i != "" and i != " "]
            row = []

            if line[0] == "BEL":
                bel_fields = [field.strip() for field in i.split(",")]
                bel_file_path = file_path.joinpath(bel_fields[1])
                bel_prefix = bel_fields[2] if len(bel_fields) > 2 else ""
                if bel_prefix == "ADD_AS_CUSTOM_PRIM":
                    bel_prefix = ""
                bels.append(parse_bel_file(bel_file_path, bel_prefix))
                if "ADD_AS_CUSTOM_PRIM" in bel_fields[2:]:
                    prims_file = get_context().proj_dir / "user_design/custom_prims.v"
                    logger.info(f"Adding bels to custom prims file: {prims_file}")
                    add_bels_to_prim(prims_file, [bels[-1]])
                continue
            if line[0] == "MATRIX":
                if len(line) <= 1:
                    raise InvalidSupertileDefinitionError(
                        f"The MATRIX line in supertile {name} has no path. "
                        "Give the switch matrix path after MATRIX."
                    )
                matrix_line_path = file_path / line[1]
                continue

            row_master = False
            for j in line:
                if j == "MASTER":
                    if len(row) == 0 or row[-1] is None:
                        raise InvalidSupertileDefinitionError(
                            f"Supertile '{name}': MASTER must follow a valid tile name."
                        )
                    row_master = True
                    continue
                if j in tile_dic:
                    tile_dic[j].part_of_super_tile = True
                    t = deepcopy(tile_dic[j])
                    row.append(t)
                    if t not in tiles:
                        tiles.append(t)
                elif j in ("Null", "NULL", "None"):
                    row.append(None)
                else:
                    raise InvalidSupertileDefinitionError(
                        f"The super tile {name} contains definitions that are not "
                        "tiles or Null."
                    )
            if row_master:
                if len(row) > 1:
                    raise InvalidSupertileDefinitionError(
                        f"Supertile '{name}': MASTER cannot be used on a row "
                        "with multiple tiles."
                    )
                row_index = len(tile_map)
                col_index = len(row) - 1
                if master_set:
                    raise InvalidSupertileDefinitionError(
                        f"Supertile '{name}': multiple MASTER tokens found."
                    )
                master_coords = (col_index, row_index)
                master_set = True
            tile_map.append(row)

        with_user_clk = any(bel.with_user_clk for bel in bels)
        # tile_dir is the supertile CSV file path, matching Tile.tile_dir.
        super_tile_csv = file_name.absolute()
        super_tile = SuperTile(
            name,
            super_tile_csv,
            tiles,
            tile_map,
            bels,
            with_user_clk,
            config_mem=empty_config_mem(
                super_tile_directory(name, super_tile_csv, tiles)
                / f"{name}_ConfigMem.csv"
            ),
        )
        super_tile.master_tile_coords = master_coords

        # The supertile switch matrix is taken from the MATRIX line (resolved
        # relative to the CSV). There is no auto-discovery: a supertile without a
        # MATRIX line simply has no switch matrix.
        st_matrix_dir: Path | None = matrix_line_path
        if st_matrix_dir is not None:
            if not st_matrix_dir.exists():
                raise InvalidSupertileDefinitionError(
                    f"Supertile '{name}': MATRIX file {st_matrix_dir} does not exist."
                )
            switch_matrix = SwitchMatrix.from_file(st_matrix_dir, name)
            validate_super_tile_matrix(
                super_tile, switch_matrix.connections, st_matrix_dir
            )
            super_tile.switch_matrix = switch_matrix

        new_supertiles.append(super_tile)

    return new_supertiles


def parse_tile_from_dir(
    tile_dir: Path,
    tile_name: str,
    is_supertile: bool,
    *,
    config_bit_mode: ConfigBitMode,
    frame_bits_per_row: int,
    max_frames_per_col: int,
) -> Tile | SuperTile:
    """Parse a single tile or supertile from its own directory.

    Reads `<tile_dir>/<tile_name>.csv` in isolation, without constructing a
    surrounding `Fabric`. For a supertile, the subtile CSVs are read first (each
    from `<tile_dir>/<subtile>/<subtile>.csv`) to build the tile dictionary the
    supertile definition references.

    Parameters
    ----------
    tile_dir : Path
        Directory containing the tile CSV and, for supertiles, the subtile
        subdirectories.
    tile_name : str
        Name of the tile or supertile to return. Also the CSV file stem.
    is_supertile : bool
        Whether the target is a supertile.
    config_bit_mode : ConfigBitMode
        How the fabric holds its configuration.
    frame_bits_per_row : int
        The fabric's `FrameBitsPerRow`.
    max_frames_per_col : int
        The fabric's `MaxFramesPerCol`.

    Raises
    ------
    FileNotFoundError
        If `<tile_dir>/<tile_name>.csv` does not exist.
    InvalidTileDefinitionError
        If a non-supertile named `tile_name` is not present in the CSV.
    InvalidSupertileDefinitionError
        If a supertile named `tile_name` is not present in the CSV.

    Returns
    -------
    Tile | SuperTile
        The parsed tile or supertile.
    """
    tile_csv = tile_dir / f"{tile_name}.csv"
    if not tile_csv.exists():
        raise FileNotFoundError(f"Tile CSV {tile_csv} does not exist")

    if not is_supertile:
        tiles, _ = parse_tiles_csv(tile_csv)
        for tile in tiles:
            if tile.name == tile_name:
                tile.config_mem = _read_config_mem(
                    tile.config_mem,
                    config_bit_mode=config_bit_mode,
                    frame_bits_per_row=frame_bits_per_row,
                    max_frames_per_col=max_frames_per_col,
                )
                return tile
        raise InvalidTileDefinitionError(f"Tile {tile_name!r} not found in {tile_csv}")

    # Collect the subtile names the supertile references. The block is scanned
    # with the same regex, comment stripping, and token filtering
    # `parse_supertiles_csv` uses, so the two agree on which cells are subtile
    # names: the `BEL`/`MATRIX` control lines and the `MASTER`/`Null` placement
    # tokens are skipped, leaving only the subtile names.
    text = re.sub(r"#.*", "", tile_csv.read_text(encoding="utf-8"))
    subtile_names: list[str] = []
    seen: set[str] = set()
    for block in re.findall(
        r"SuperTILE(.*?)EndSuperTILE", text, re.MULTILINE | re.DOTALL
    ):
        # block[0] is the `SuperTILE,<name>` header remainder and the last line
        # is the empty line before `EndSuperTILE`; the tile map is between.
        for raw_line in block.split("\n")[1:-1]:
            line = [cell for cell in raw_line.split(",") if cell not in ("", " ")]
            if not line or line[0] in ("BEL", "MATRIX"):
                continue
            for cell in line:
                if cell in ("MASTER", "Null", "NULL", "None") or cell in seen:
                    continue
                seen.add(cell)
                subtile_names.append(cell)

    tile_dic: dict[str, Tile] = {}
    for subtile_name in subtile_names:
        subtile_csv = tile_dir / subtile_name / f"{subtile_name}.csv"
        tiles, _ = parse_tiles_csv(subtile_csv)
        for tile in tiles:
            tile.config_mem = _read_config_mem(
                tile.config_mem,
                config_bit_mode=config_bit_mode,
                frame_bits_per_row=frame_bits_per_row,
                max_frames_per_col=max_frames_per_col,
            )
        tile_dic.update({tile.name: tile for tile in tiles})

    supertiles = parse_supertiles_csv(tile_csv, tile_dic)
    for supertile in supertiles:
        if supertile.name == tile_name:
            supertile.config_mem = _read_config_mem(
                supertile.config_mem,
                config_bit_mode=config_bit_mode,
                frame_bits_per_row=frame_bits_per_row,
                max_frames_per_col=max_frames_per_col,
            )
            return supertile
    raise InvalidSupertileDefinitionError(
        f"SuperTile {tile_name!r} not found in {tile_csv}"
    )


def _add_unique_tiles(tile_dic: dict[str, Tile], new_tiles: list[Tile]) -> None:
    """Add `new_tiles` to `tile_dic`, raising on a name that is already there."""
    for new_tile in new_tiles:
        if new_tile.name in tile_dic:
            raise InvalidFabricDefinitionError(
                f"Tile {new_tile.name} is defined in both "
                f"{tile_dic[new_tile.name].tile_dir} and {new_tile.tile_dir}; "
                "rename one or remove a Tile line."
            )
        tile_dic[new_tile.name] = new_tile


def _add_unique_supertiles(
    super_tile_dic: dict[str, SuperTile], new_supertiles: list[SuperTile]
) -> None:
    """Add `new_supertiles` to `super_tile_dic`, raising on a repeated name."""
    for new_supertile in new_supertiles:
        if new_supertile.name in super_tile_dic:
            raise InvalidFabricDefinitionError(
                f"Supertile {new_supertile.name} is defined in both "
                f"{super_tile_dic[new_supertile.name].tile_dir} and "
                f"{new_supertile.tile_dir}; rename one or remove a Supertile line."
            )
        super_tile_dic[new_supertile.name] = new_supertile


def parse_fabric_csv(file_name: str | Path) -> Fabric:
    """Parse a CSV file and returns a fabric object.

    Parameters
    ----------
    file_name : str | Path
        Path of the CSV file.

    Raises
    ------
    FileNotFoundError
        If the input does not exist.
    InvalidFabricDefinitionError
        If the fabric definition is invalid.
    InvalidFabricParameterError
        If the fabric parameter is invalid.
    InvalidFileTypeError
        If the input file is not a CSV file.

    Returns
    -------
    Fabric
        The fabric object.
    """
    csv_file = Path(file_name).absolute()
    if csv_file.suffix != ".csv":
        raise InvalidFileTypeError("File must be a csv file")

    if not csv_file.exists():
        raise FileNotFoundError(f"File {csv_file} does not exist.")

    file_path = csv_file.parent

    with csv_file.open() as f:
        file = f.read()
        file = re.sub(r"#.*", "", file)

    # read in the csv file and part them
    if fabric_description := re.search(
        r"FabricBegin(.*?)FabricEnd", file, re.MULTILINE | re.DOTALL
    ):
        fabric_description = fabric_description.group(1)
    else:
        raise InvalidFabricDefinitionError(
            "Cannot find FabricBegin and FabricEnd in csv file."
        )

    if parameters := re.search(
        r"ParametersBegin(.*?)ParametersEnd", file, re.MULTILINE | re.DOTALL
    ):
        parameters = parameters.group(1)
    else:
        raise InvalidFabricDefinitionError(
            "Cannot find ParametersBegin and ParametersEnd in csv file."
        )

    fabric_description = fabric_description.split("\n")
    parameters = parameters.split("\n")

    common_wire_pair: list[tuple[str, str]] = []
    fabric_tiles = []
    tile_dic: dict[str, Tile] = {}
    unused_tile_dic = {}

    super_tile_dic: dict[str, SuperTile] = {}
    unused_super_tile_dic = {}

    # PreserveListOrder controls the canonical .list mux-input ordering, so it
    # must be known before any tile is parsed (a tile may precede it in the CSV).
    preserve_list_order = False
    for line in parameters:
        fields = [f.strip() for f in line.split(",") if f.strip()]
        if fields and fields[0].startswith("PreserveListOrder"):
            if len(fields) < 2 or fields[1] not in ("TRUE", "FALSE"):
                raise InvalidFabricParameterError(
                    "PreserveListOrder requires a value of TRUE or FALSE"
                )
            preserve_list_order = fields[1] == "TRUE"

    # For backwards compatibility parse tiles in fabric config
    new_tiles, new_common_wire_pair = parse_tiles_csv(csv_file, preserve_list_order)
    _add_unique_tiles(tile_dic, new_tiles)
    common_wire_pair += new_common_wire_pair

    new_supertiles = parse_supertiles_csv(csv_file, tile_dic)
    _add_unique_supertiles(super_tile_dic, new_supertiles)

    if new_tiles or new_supertiles:
        logger.warning(
            f"Deprecation warning: {csv_file} should not contain tile descriptions."
        )

    # parse the parameters
    height = 0
    width = 0
    config_bit_mode = DEFAULT_CONFIG_BIT_MODE
    frame_bits_per_row = FRAME_BITS_PER_ROW
    max_frames_per_col = MAX_FRAMES_PER_COL
    package = f"{DEFAULT_PACKAGE};"
    generate_delay_in_switch_matrix = DEFAULT_SWITCH_MATRIX_DELAY
    multiplexer_style = DEFAULT_MULTIPLEXER_STYLE
    super_tile_enable = DEFAULT_SUPER_TILE_ENABLE
    disable_user_clk = DEFAULT_DISABLE_USER_CLK
    user_clk_side = DEFAULT_USER_CLK_SIDE
    multi_clk_domains = DEFAULT_MULTI_CLK_DOMAINS

    for i in parameters:
        i = i.split(",")
        i = [j for j in i if j != ""]
        i = [i.strip() for i in i]
        if not i:
            continue
        if i[0].startswith("Tile"):
            if "GENERATE" in i:
                raise InvalidFabricDefinitionError(
                    f"The entry `{','.join(i)}` is no longer supported. Run "
                    f"generate_custom_tile_config {i[1]} and reference the "
                    "generated tile CSV instead (supertiles are registered "
                    "automatically)."
                )

            tile_csv = file_path.joinpath(i[1])
            new_tiles, new_common_wire_pair = parse_tiles_csv(
                tile_csv, preserve_list_order
            )
            if not new_tiles:
                raise InvalidFabricDefinitionError(
                    f"Tile CSV {tile_csv} defines no TILE…EndTILE block; add one or "
                    "remove the Tile line."
                )
            _add_unique_tiles(tile_dic, new_tiles)
            common_wire_pair += new_common_wire_pair
        elif i[0].startswith("Supertile"):
            _add_unique_supertiles(
                super_tile_dic, parse_supertiles_csv(file_path.joinpath(i[1]), tile_dic)
            )
        elif i[0].startswith("ConfigBitMode"):
            if i[1] == "frame_based":
                config_bit_mode = ConfigBitMode.FRAME_BASED
            elif i[1] == "FlipFlopChain":
                config_bit_mode = ConfigBitMode.FLIPFLOP_CHAIN
            else:
                raise InvalidFabricParameterError(
                    f"Invalid config bit mode {i[1]} in parameters. "
                    "Valid options are frame_based and FlipFlopChain."
                )
        elif i[0].startswith("FrameBitsPerRow"):
            frame_bits_per_row = int(i[1])
        elif i[0].startswith("MaxFramesPerCol"):
            max_frames_per_col = int(i[1])
        elif i[0].startswith("Package"):
            package = i[1]
        elif i[0].startswith("GenerateDelayInSwitchMatrix"):
            generate_delay_in_switch_matrix = int(i[1])
        elif i[0].startswith("MultiplexerStyle"):
            if i[1] == "custom":
                multiplexer_style = MultiplexerStyle.CUSTOM
            elif i[1] == "generic":
                multiplexer_style = MultiplexerStyle.GENERIC
            else:
                raise InvalidFabricParameterError(
                    f"Invalid multiplexer style {i[1]} in parameters. "
                    "Valid options are custom and generic."
                )
        elif i[0].startswith("SuperTileEnable"):
            if i[1] not in ("TRUE", "FALSE"):
                raise InvalidFabricParameterError(
                    f"Invalid SuperTileEnable {i[1]} in parameters. "
                    "Valid options are TRUE and FALSE."
                )
            super_tile_enable = i[1] == "TRUE"
        elif i[0].startswith("DisableUserCLK"):
            if i[1] not in ("TRUE", "FALSE"):
                raise InvalidFabricParameterError(
                    f"Invalid DisableUserCLK {i[1]} in parameters. "
                    "Valid options are TRUE and FALSE."
                )
            disable_user_clk = i[1] == "TRUE"
        elif i[0].startswith("UserCLKDirection"):
            if i[1] not in USER_CLK_DIRECTIONS:
                raise InvalidFabricParameterError(
                    f"Invalid UserCLKDirection {i[1]} in parameters. "
                    f"Valid options are {', '.join(USER_CLK_DIRECTIONS)}."
                )
            user_clk_side = USER_CLK_DIRECTIONS[i[1]]
        elif i[0].startswith("MultiClkDomains"):
            if i[1] not in ("TRUE", "FALSE"):
                raise InvalidFabricParameterError(
                    f"Invalid MultiClkDomains {i[1]} in parameters. "
                    "Valid options are TRUE and FALSE."
                )
            multi_clk_domains = i[1] == "TRUE"
        elif i[0].startswith("PreserveListOrder"):
            # Consumed and validated by the pre-scan above (it must be known
            # before any tile is parsed); accepted here so it is not rejected.
            pass
        else:
            raise InvalidFabricParameterError(
                f"The following parameter is not valid: {i}"
            )

    # form the fabric data structure
    used_tile = set()
    for f in fabric_description:
        fabric_line_tmp = f.split(",")
        fabric_line_tmp = [i for i in fabric_line_tmp if i != ""]
        fabric_line_tmp = [i.strip() for i in fabric_line_tmp]
        if not fabric_line_tmp:
            continue
        fabric_line = []
        for i in fabric_line_tmp:
            if i in tile_dic:
                fabric_line.append(deepcopy(tile_dic[i]))
                used_tile.add(i)
            elif i == "Null" or i == "NULL" or i == "None":
                fabric_line.append(None)
            else:
                raise InvalidFabricDefinitionError(
                    f"Unknown tile {i} in fabric description. "
                    "Please check the tile definitions."
                )
        fabric_tiles.append(fabric_line)

    for i in list(tile_dic.keys()):
        if i not in used_tile:
            logger.info(
                f"Tile {i} is not used in the fabric. Removing from tile dictionary."
            )
            unused_tile_dic[i] = tile_dic[i]
            del tile_dic[i]
    for i in list(super_tile_dic.keys()):
        subtile_names = [j.name for j in super_tile_dic[i].tiles]
        placed = [name for name in subtile_names if name in used_tile]
        missing = [name for name in subtile_names if name not in used_tile]
        if placed and missing:
            raise InvalidFabricDefinitionError(
                f"Supertile {i} is only partly placed (missing {missing}); place all "
                f"its subtiles or remove {placed} from the fabric."
            )
        if missing:
            logger.info(
                f"Supertile {i} is not used in the fabric. "
                "Removing from tile dictionary."
            )
            unused_super_tile_dic[i] = super_tile_dic[i]
            del super_tile_dic[i]

    height = len(fabric_tiles)
    width = len(fabric_tiles[0])
    ragged = [y for y, row in enumerate(fabric_tiles) if len(row) != width]
    if ragged:
        raise InvalidFabricDefinitionError(
            f"Fabric rows {ragged} do not have {width} tiles like row 0. "
            "Give every fabric row the same number of cells, using NULL for "
            "empty ones."
        )

    # Read after every parameter row is known. Grid cells are deep copies made
    # above, so the memory lives on the tile types.
    holders = (
        list(tile_dic.values())
        + list(unused_tile_dic.values())
        + list(super_tile_dic.values())
        + list(unused_super_tile_dic.values())
    )
    for holder in holders:
        holder.config_mem = _read_config_mem(
            holder.config_mem,
            config_bit_mode=config_bit_mode,
            frame_bits_per_row=frame_bits_per_row,
            max_frames_per_col=max_frames_per_col,
        )

    return Fabric(
        fabric_dir=csv_file,
        tile=fabric_tiles,
        number_of_columns=width,
        number_of_rows=height,
        config_bit_mode=config_bit_mode,
        frame_bits_per_row=frame_bits_per_row,
        max_frames_per_col=max_frames_per_col,
        package=package,
        generate_delay_in_switch_matrix=generate_delay_in_switch_matrix,
        multiplexer_style=multiplexer_style,
        number_of_brams=int(height / 2),
        super_tile_enable=super_tile_enable,
        disable_user_clk=disable_user_clk,
        user_clk_side=user_clk_side,
        multi_clk_domains=multi_clk_domains,
        tile_dic=tile_dic,
        super_tile_dic=super_tile_dic,
        unused_tile_dic=unused_tile_dic,
        unused_super_tile_dic=unused_super_tile_dic,
        common_wire_pair=common_wire_pair,
    )
