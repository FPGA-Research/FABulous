"""Tile generation module for FABulous FPGA architecture.

This module generates RTL code for individual tiles and super tiles within an FPGA
fabric. It handles the integration of Basic Elements of Logic (BELs), switch matrices,
and configuration infrastructure into complete tile implementations.

Key features:
- Individual tile RTL generation with BEL instantiation
- Switch matrix integration and port mapping
- Configuration data routing and management
- Supertile wrapper generation for hierarchical designs
- Support for both VHDL and Verilog code generation
- External I/O port handling and clock distribution
"""

from collections import defaultdict
from pathlib import Path

from fabulous.custom_exception import InvalidSupertileDefinitionError
from fabulous.fabric_definition.define import (
    IO,
    USER_CLK_PREDECESSOR,
    ConfigBitMode,
    Direction,
    Side,
    grid_at,
)
from fabulous.fabric_definition.fabric import resolve_wire_pair
from fabulous.fabric_definition.port import NULL_PORT_NAME
from fabulous.fabric_definition.supertile import SuperTile
from fabulous.fabric_definition.tile import Tile
from fabulous.fabric_generator.code_generator.code_generator import CodeGenerator
from fabulous.fabric_generator.code_generator.code_generator_verilog import (
    VerilogCodeGenerator,
)
from fabulous.fabric_generator.code_generator.code_generator_vhdl import (
    VHDLCodeGenerator,
)


def generate_tile(
    writer: CodeGenerator,
    tile: Tile,
    frame_bits_per_row: int = 32,
    max_frame_per_col: int = 20,
    disable_user_clk: bool = False,
    config_bit_mode: ConfigBitMode = ConfigBitMode.FRAME_BASED,
) -> None:
    """Generate the RTL code for a tile given the tile object.

    This function creates the complete RTL implementation for a tile, including:
    - Port declarations for all tile connections
    - BEL instantiations with proper port mapping
    - Switch matrix instantiation and connections
    - Configuration infrastructure (frame-based or FlipFlop chain)
    - Clock and reset signal distribution
    - Jump wire handling for long-distance connections

    We first check if we need a configuration port. Currently we assume that each
    primitive needs a configuration port. However, a switch matrix can have no switch
    matrix multiplexers (e.g., when only bouncing back in border termination tiles)

    TODO: we don't do this and always create a configuration port for each tile.
    This dangle the CLK and MODE ports hanging in the air, which will throw a warning

    Each switch matrix entity is build up is a specific order:
    1.a) interconnect wire INPUTS (in the order defined by the fabric file,)
    2.a) BEL primitive INPUTS (in the order the BEL-VHDLs are listed
         in the fabric CSV) within each BEL, the order from the entity is maintained
         Note that INPUTS refers to the view of the switch matrix!
         Which corresponds to BEL outputs at the actual BEL
    3.a) JUMP wire INPUTS (in the order defined by the fabric file)
    1.b) interconnect wire OUTPUTS
    2.b) BEL primitive OUTPUTS
         Again: OUTPUTS refers to the view of the switch matrix which corresponds to
                BEL inputs at the actual BEL
    3.b) JUMP wire OUTPUTS
    The switch matrix uses single bit ports (std_logic and not std_logic_vector)!!!


    Parameters
    ----------
    writer : CodeGenerator
        The code generator instance for RTL output
    tile : Tile
        The tile object containing BELs and port information
    frame_bits_per_row : int
        Number of configuration bits per row for frame-based configuration
    max_frame_per_col : int
        Maximum number of frames per column for frame-based configuration
    disable_user_clk : bool
        If True, the UserCLK port will not be generated or connected
    config_bit_mode : ConfigBitMode
        The configuration bit mode to use (frame-based or FlipFlop chain)

    Raises
    ------
    FileNotFoundError
        Only raised for VHDL output. If required component files
        (e.g., switch matrix or config memory) are missing.
    """
    all_jump_wire_list = []

    writer.add_header(f"{tile.name}")
    writer.add_parameter_start(indent_level=1)
    if isinstance(writer, VerilogCodeGenerator):  # emulation only in Verilog
        max_bits = frame_bits_per_row * max_frame_per_col
        writer.add_preproc_if_def("EMULATION")
        writer.add_parameter(
            "Emulate_Bitstream",
            f"[{max_bits - 1}:0]",
            f"{max_bits}'b0",
            indent_level=2,
        )
        writer.add_preproc_endif()
    writer.add_parameter(
        "MaxFramesPerCol", "integer", max_frame_per_col, indent_level=2
    )
    writer.add_parameter(
        "FrameBitsPerRow", "integer", frame_bits_per_row, indent_level=2
    )
    if tile.global_config_bits > 0:
        writer.add_parameter(
            "NoConfigBits", "integer", tile.global_config_bits, indent_level=2
        )

    writer.add_parameter_end(indent_level=1)
    writer.add_port_start(indent_level=1)

    # holder for each direction of port string
    port_list = (
        tile.get_north_side_ports()
        + tile.get_east_side_ports()
        + tile.get_west_side_ports()
        + tile.get_south_side_ports()
    )

    side_of_port = None
    for port in port_list:
        if side_of_port is not port.side_of_tile:
            side_of_port = port.side_of_tile
            writer.add_comment(str(side_of_port), on_new_line=True)
        # destination port are input to the tile
        # source port are output of the tile
        wire_size = (abs(port.x_offset) + abs(port.y_offset)) * port.wire_count - 1
        writer.add_port_vector(port.name, port.io_direction, wire_size, indent_level=2)
        writer.add_comment(str(port), indent_level=2, on_new_line=False)

    # SJUMP ports: OUTPUT exits toward supertile SM; INPUT enters from supertile SM
    sjump_ports = tile.get_sjump_ports()
    if sjump_ports:
        writer.add_comment(
            "SJUMP ports (supertile BEL interface)", on_new_line=True, indent_level=1
        )
        for p in sjump_ports:
            writer.add_port_vector(
                p.name, p.io_direction, f"{p.wire_count}-1", indent_level=2
            )

    # now we have to scan all BELs if they use external pins,
    # because they have to be exported to the tile entity
    external_ports = []
    for i in tile.bels:
        for p in i.external_input_ports:
            writer.add_port_scalar(p.name, IO.INPUT, indent_level=2)
        for p in i.external_output_ports:
            writer.add_port_scalar(p.name, IO.OUTPUT, indent_level=2)
        external_ports += [p.name for p in i.external_input_ports]
        external_ports += [p.name for p in i.external_output_ports]

    # if we found BELs with top-level IO ports, we just pass them through
    shared_external_ports = set()
    for i in tile.bels:
        shared_external_ports.update(i.shared_port)

    writer.add_comment("Tile IO ports from BELs", on_new_line=True, indent_level=1)

    if not disable_user_clk:
        writer.add_port_scalar("UserCLK", IO.INPUT, indent_level=2)
        writer.add_port_scalar("UserCLKo", IO.OUTPUT, indent_level=2)

    if config_bit_mode == ConfigBitMode.FRAME_BASED:
        writer.add_port_vector(
            "FrameData", IO.INPUT, "FrameBitsPerRow-1", indent_level=2
        )
        writer.add_comment("CONFIG_PORT", on_new_line=False, end="")
        writer.add_port_vector(
            "FrameData_O", IO.OUTPUT, "FrameBitsPerRow-1", indent_level=2
        )
        writer.add_port_vector(
            "FrameStrobe", IO.INPUT, "MaxFramesPerCol-1", indent_level=2
        )
        writer.add_comment("CONFIG_PORT", on_new_line=False, end="")
        writer.add_port_vector(
            "FrameStrobe_O", IO.OUTPUT, "MaxFramesPerCol-1", indent_level=2
        )

    elif config_bit_mode == ConfigBitMode.FLIPFLOP_CHAIN:
        writer.add_port_scalar("CONFin", IO.INPUT, indent_level=2)
        writer.add_port_scalar("CONFout", IO.OUTPUT, indent_level=2)
        writer.add_port_scalar("CONF_CLK", IO.INPUT, indent_level=2)

    writer.add_comment("global", on_new_line=True, indent_level=1)

    writer.add_port_end()
    writer.add_header_end(f"{tile.name}")
    writer.add_design_description_start(f"{tile.name}")

    # insert switch matrix and config_mem component declaration
    if isinstance(writer, VHDLCodeGenerator):
        # insert CLB, I/O (or whatever BEL) component declaration
        # specified in the fabric csv file after the 'BEL' key word
        # we use this list to check if we have seen a BEL description
        # before so we only insert one component declaration
        bel_vhdl_riles_processed = []
        for i in tile.bels:
            if i.src not in bel_vhdl_riles_processed:
                bel_vhdl_riles_processed.append(i.src)
                writer.add_component_declaration_for_file(i.src)

        base_path = Path(writer.out_file_name).parent

        if (base_path / f"{tile.name}_switch_matrix.vhdl").exists():
            writer.add_component_declaration_for_file(
                f"{base_path}/{tile.name}_switch_matrix.vhdl"
            )
        else:
            raise FileNotFoundError(
                f"Could not find {tile.name}_switch_matrix.vhdl in {base_path} "
                "Need to run matrix generation first"
            )

        if tile.global_config_bits > 0 and config_bit_mode == ConfigBitMode.FRAME_BASED:
            if (base_path / f"{tile.name}_ConfigMem.vhdl").exists():
                writer.add_component_declaration_for_file(
                    f"{base_path}/{tile.name}_ConfigMem.vhdl"
                )
            else:
                raise FileNotFoundError(
                    f"Could not find {tile.name}_ConfigMem.vhdl in {base_path} "
                    "config_mem generation first"
                )

    # signal declarations
    writer.add_comment("signal declarations", on_new_line=True)
    # BEL port wires
    writer.add_comment("BEL ports (e.g., slices)", on_new_line=True)
    repeat_declaration = set()
    for bel in tile.bels:
        for p in bel.input_ports + bel.output_ports:
            if p.name not in repeat_declaration:
                writer.add_connection_scalar(p.name)
                repeat_declaration.add(f"{bel.prefix}{p.name}")

    # Jump wires
    writer.add_comment("Jump wires", on_new_line=True)
    for p in tile.ports_info:
        if p.wire_direction == Direction.JUMP:
            if p.source_name != "NULL" and p.destination_name != "NULL" and p.is_output:
                writer.add_connection_vector(p.name, f"{p.wire_count}-1")

            for k in range(p.wire_count):
                all_jump_wire_list.append(f"{p.name}( {k} )")

    # SJUMP ports are module ports (declared above) and are wired to the switch
    # matrix directly in the instantiation below, so they need no internal wire.

    # internal configuration data signal to daisy-chain all BELs
    # (if any and in the order they are listed in the fabric.csv)
    writer.add_comment(
        "internal configuration data signal to daisy-chain all BELs (if any and in "
        "the order they are listed in the fabric.csv)",
        on_new_line=True,
    )

    # the signal has to be number of BELs+2 bits wide (Bel_counter+1 downto 0)
    # we chain switch matrices only to the configuration port,
    # if they really contain configuration bits
    # i.e. switch matrices have a config port which is indicated by
    # `NumberOfConfigBits:0 is false`

    # The following conditional as intended to only generate the config_data signal if
    # really anything is actually configured
    # however, we leave it and just use this signal as conf_data(0 downto 0) for simply
    # touting through CONFin to CONFout
    # maybe even useful if we want to add a buffer here

    # all the signal wire need to declare first for compatibility with VHDL
    if tile.global_config_bits > 0:
        writer.add_connection_vector("ConfigBits", "NoConfigBits-1", 0)
        writer.add_connection_vector("ConfigBits_N", "NoConfigBits-1", 0)

    if config_bit_mode == ConfigBitMode.FRAME_BASED:
        writer.add_new_line()
        writer.add_comment("Connection for outgoing wires", on_new_line=True)
        writer.add_connection_vector("FrameData_i", "FrameBitsPerRow-1", 0)
        writer.add_connection_vector("FrameData_O_i", "FrameBitsPerRow-1", 0)
        writer.add_connection_vector("FrameStrobe_i", "MaxFramesPerCol-1", 0)
        writer.add_connection_vector("FrameStrobe_O_i", "MaxFramesPerCol-1", 0)

    added = set()
    for port in tile.ports_info:
        span = abs(port.x_offset) + abs(port.y_offset)
        if (port.source_name, port.destination_name) in added:
            continue
        if span >= 2 and port.source_name != "NULL" and port.destination_name != "NULL":
            high_bound_index = span * port.wire_count - 1
            writer.add_connection_vector(f"{port.destination_name}_i", high_bound_index)
            writer.add_connection_vector(
                f"{port.source_name}_i", high_bound_index - port.wire_count
            )
            added.add((port.source_name, port.destination_name))

    writer.add_new_line()
    writer.add_logic_start()

    if config_bit_mode == ConfigBitMode.FRAME_BASED:
        # buffer FrameData signals
        writer.add_assign_scalar("FrameData_O_i", "FrameData_i")
        writer.add_new_line()
        for i in range(frame_bits_per_row):
            writer.add_instantiation(
                "my_buf",
                f"data_inbuf_{i}",
                ports_pairs=[("A", f"FrameData[{i}]"), ("X", f"FrameData_i[{i}]")],
            )
        for i in range(frame_bits_per_row):
            writer.add_instantiation(
                "my_buf",
                f"data_outbuf_{i}",
                ports_pairs=[
                    ("A", f"FrameData_O_i[{i}]"),
                    ("X", f"FrameData_O[{i}]"),
                ],
            )

        # strobe is always added even when config bits are 0
        writer.add_assign_scalar("FrameStrobe_O_i", "FrameStrobe_i")
        writer.add_new_line()
        for i in range(max_frame_per_col):
            writer.add_instantiation(
                "my_buf",
                f"strobe_inbuf_{i}",
                ports_pairs=[("A", f"FrameStrobe[{i}]"), ("X", f"FrameStrobe_i[{i}]")],
            )

        for i in range(max_frame_per_col):
            writer.add_instantiation(
                "my_buf",
                f"strobe_outbuf_{i}",
                ports_pairs=[
                    ("A", f"FrameStrobe_O_i[{i}]"),
                    ("X", f"FrameStrobe_O[{i}]"),
                ],
            )

    elif (
        config_bit_mode == ConfigBitMode.FLIPFLOP_CHAIN and tile.global_config_bits == 0
    ):
        writer.add_comment(
            "Passthrough scan chain for unconfigured tile", on_new_line=True
        )
        writer.add_assign_scalar("CONFout", "CONFin")

    added = set()
    for port in tile.ports_info:
        span = abs(port.x_offset) + abs(port.y_offset)
        if (port.source_name, port.destination_name) in added:
            continue
        if span >= 2 and port.source_name != "NULL" and port.destination_name != "NULL":
            high_bound_index = span * port.wire_count - 1
            # using scalar assignment to connect the two vectors
            # could replace with assign as vector,
            # but will lose the - wire_count readability
            writer.add_assign_scalar(
                f"{port.source_name}_i[{high_bound_index}-{port.wire_count}:0]",
                f"{port.destination_name}_i[{high_bound_index}:{port.wire_count}]",
            )
            writer.add_new_line()
            for i in range(high_bound_index - port.wire_count + 1):
                writer.add_instantiation(
                    "my_buf",
                    f"{port.destination_name}_inbuf_{i}",
                    ports_pairs=[
                        ("A", f"{port.destination_name}[{i + port.wire_count}]"),
                        ("X", f"{port.destination_name}_i[{i + port.wire_count}]"),
                    ],
                )
            for i in range(high_bound_index - port.wire_count + 1):
                writer.add_instantiation(
                    "my_buf",
                    f"{port.source_name}_outbuf_{i}",
                    ports_pairs=[
                        ("A", f"{port.source_name}_i[{i}]"),
                        ("X", f"{port.source_name}[{i}]"),
                    ],
                )

            added.add((port.source_name, port.destination_name))

    if not disable_user_clk:
        writer.add_instantiation(
            "clk_buf",
            "inst_clk_buf",
            ports_pairs=[("A", "UserCLK"), ("X", "UserCLKo")],
        )

    writer.add_new_line()

    if config_bit_mode == ConfigBitMode.FRAME_BASED and tile.global_config_bits > 0:
        writer.add_comment("configuration storage latches", on_new_line=True)
        writer.add_instantiation(
            comp_name=f"{tile.name}_ConfigMem",
            comp_ins_name=f"Inst_{tile.name}_ConfigMem",
            ports_pairs=[
                ("FrameData", "FrameData"),
                ("FrameStrobe", "FrameStrobe"),
                ("ConfigBits", "ConfigBits"),
                ("ConfigBits_N", "ConfigBits_N"),
            ],
            emulate_param_pairs=[("Emulate_Bitstream", "Emulate_Bitstream")],
        )

    elif (
        config_bit_mode == ConfigBitMode.FLIPFLOP_CHAIN and tile.global_config_bits > 0
    ):
        writer.add_comment("configuration storage FlipFlop", on_new_line=True)
        writer.add_instantiation(
            comp_name=f"{tile.name}_ConfigMem",
            comp_ins_name=f"Inst_{tile.name}_ConfigMem",
            ports_pairs=[
                ("CONFin", "CONFin"),
                ("CONFout", "CONFout"),
                ("CONF_CLK", "CONF_CLK"),
                ("ConfigBits", "ConfigBits"),
                ("ConfigBits_N", "ConfigBits_N"),
            ],
            emulate_param_pairs=[("Emulate_Bitstream", "Emulate_Bitstream")],
        )

    # BEL component instantiations
    if tile.bels:
        writer.add_new_line()
        writer.add_comment("BEL component instantiations", on_new_line=True)

    bel_config_bits_counter = 0
    for bel in tile.bels:
        port_dict = defaultdict(list)
        ports_pairs = []
        signal = []
        userclk_pair = None

        # build port list for internal and external ports
        for port_type, bel_ports in bel.ports_vectors.items():
            if port_type in ["external", "internal"]:
                for port_name, info in bel_ports.items():
                    _direction, width = info
                    if width > 1:
                        port_dict[port_name] = [
                            (f"{bel.prefix}{port_name}{i}", f"{i}")
                            for i in range(width)
                        ]
                    else:
                        port_dict[port_name] = [
                            (f"{bel.prefix}{port_name}", f"{i}") for i in range(width)
                        ]

        # Shared ports
        for port in bel.shared_port:
            if port[0] == "UserCLK":
                if not disable_user_clk:
                    userclk_pair = (port[0], port[0])
            else:
                ports_pairs.append((port[0], port[0]))

        for portname, ports in port_dict.items():
            if len(ports) > 1:
                # Sort ports based on bit significance.
                ports.sort(key=lambda x: int(x[1]))
                # Concatenate the ports in the correct order.
                concatenated_ports = ", ".join(port for port, _ in ports[::-1])
                ports_pairs.append((portname, f"{{{concatenated_ports}}}"))
            else:
                # Single port, no need for concatenation.
                single_port = ports[0][0]
                ports_pairs.append((portname, single_port))

        # Makes sure UserCLK is after ports.
        if userclk_pair is not None:
            ports_pairs.append(userclk_pair)

        if bel.config_bit > 0:
            ports_pairs.append(
                (
                    "ConfigBits",
                    f"ConfigBits[{bel_config_bits_counter + bel.config_bit}-1:"
                    f"{bel_config_bits_counter}]",
                )
            )

        writer.add_instantiation(
            comp_name=bel.name,
            comp_ins_name=f"Inst_{bel.prefix}{bel.name}",
            ports_pairs=ports_pairs,
        )

        bel_config_bits_counter += bel.config_bit

    ports_pairs = []
    # normal input wire (excludes JUMP and SJUMP, which are handled separately;
    # otherwise SJUMP inputs would be bound twice in the switch-matrix instance)
    for i in tile.ports_info:
        if i.wire_direction not in (Direction.JUMP, Direction.SJUMP) and i.is_input:
            ports_pairs += list(
                zip(
                    i.expand_port_info_by_name(),
                    i.expand_port_info_by_name(indexed=True),
                    strict=True,
                )
            )
    # bel input wire (bel output is input to switch matrix)
    for bel in tile.bels:
        for p in bel.output_ports:
            ports_pairs.append((p.name, p.name))

    # jump input wire
    port, signal = [], []
    for i in tile.ports_info:
        if i.wire_direction == Direction.JUMP and i.is_input:
            port += i.expand_port_info_by_name()
        if i.wire_direction == Direction.JUMP and i.is_output:
            signal += i.expand_port_info_by_name(indexed=True)

    ports_pairs += list(zip(port, signal, strict=True))

    # normal output wire (excludes JUMP and SJUMP which are handled separately)
    for i in tile.ports_info:
        if i.wire_direction not in (Direction.JUMP, Direction.SJUMP) and i.is_output:
            ports_pairs += list(
                zip(
                    i.expand_port_info_by_name(),
                    i.expand_port_info_by_name_top(indexed=True),
                    strict=True,
                )
            )

    # bel output wire (bel input is input to switch matrix)
    for bel in tile.bels:
        for p in bel.input_ports:
            ports_pairs.append((p.name, p.name))

    # jump output wire
    port, signal = [], []
    for i in tile.ports_info:
        if i.wire_direction == Direction.JUMP and i.is_output:
            port += i.expand_port_info_by_name()
        if i.wire_direction == Direction.JUMP and i.is_output:
            signal += i.expand_port_info_by_name(indexed=True)

    ports_pairs += list(zip(port, signal, strict=True))

    # sjump output wire - SM drives SJUMP OUTPUT signals exiting to supertile SM
    port, signal = [], []
    for i in tile.ports_info:
        if i.wire_direction == Direction.SJUMP and i.is_output:
            port += i.expand_port_info_by_name()
            signal += i.expand_port_info_by_name(indexed=True)

    ports_pairs += list(zip(port, signal, strict=True))

    # sjump input wire - SJUMP INPUT signals enter SM as sources from supertile SM.
    # The tile port is a vector, so index into it (Q[0]) rather than using the
    # scalar SM-port name (Q0), which would be a floating implicit wire.
    port, signal = [], []
    for i in tile.ports_info:
        if i.wire_direction == Direction.SJUMP and i.is_input:
            port += i.expand_port_info_by_name()
            signal += i.expand_port_info_by_name(indexed=True)

    ports_pairs += list(zip(port, signal, strict=True))

    if tile.switch_matrix.no_config_bits > 0:
        ports_pairs.append(
            (
                "ConfigBits",
                f"ConfigBits[{tile.global_config_bits}-1:{bel_config_bits_counter}]",
            )
        )
        ports_pairs.append(
            (
                "ConfigBits_N",
                f"ConfigBits_N[{tile.global_config_bits}-1:{bel_config_bits_counter}]",
            )
        )

    writer.add_instantiation(
        comp_name=f"{tile.name}_switch_matrix",
        comp_ins_name=f"Inst_{tile.name}_switch_matrix",
        ports_pairs=ports_pairs,
    )

    writer.add_design_description_end()
    writer.write_to_file()


def generate_super_tile(
    writer: CodeGenerator,
    super_tile: SuperTile,
    frame_bits_per_row: int = 32,
    max_frame_per_col: int = 20,
    disable_user_clk: bool = False,
    config_bit_mode: ConfigBitMode = ConfigBitMode.FRAME_BASED,
    user_clk_side: Side = Side.SOUTH,
) -> None:
    """Generate a super tile wrapper for given super tile.

    Creates a hierarchical wrapper that instantiates multiple individual tiles
    and manages their interconnections. The supertile handles:
    - Internal tile-to-tile connections within the supertile
    - External port mapping to fabric-level connections
    - Configuration data distribution to sub-tiles
    - Clock signal routing and buffering
    - External I/O port aggregation

    Parameters
    ----------
    writer : CodeGenerator
        The code generator instance for RTL output
    super_tile : SuperTile
        Super tile object containing tile map and configuration
    frame_bits_per_row : int
        Number of configuration bits per row for frame-based configuration
    max_frame_per_col : int
        Maximum number of frames per column for frame-based configuration
    disable_user_clk : bool
        If True, the UserCLK port will not be generated or connected
    config_bit_mode : ConfigBitMode
        The configuration bit mode to use (frame-based or FlipFlop chain)
    user_clk_side : Side
        Side on which UserCLK enters each subtile; the chain runs towards the
        opposite side. Default SOUTH (S->N ladder).

    Raises
    ------
    FileNotFoundError
        If the supertile's switch matrix or ConfigMem HDL file is expected
        (per the instantiation conditions) but missing; run matrix / config_mem
        generation first.
    InvalidSupertileDefinitionError
        If an input on an inner edge has no output of the same channel on the
        neighbouring subtile.
    """
    writer.add_header(f"{super_tile.name}")
    writer.add_parameter_start(indent_level=1)
    if isinstance(writer, VerilogCodeGenerator):
        writer.add_preproc_if_def("EMULATION")
        max_bits = frame_bits_per_row * max_frame_per_col
        for y, row in enumerate(super_tile.tile_map):
            for x, tile in enumerate(row):
                if not tile:
                    continue
                writer.add_parameter(
                    f"Tile_X{x}Y{y}_Emulate_Bitstream",
                    f"[{max_bits - 1}:0]",
                    f"{max_bits}'b0",
                    indent_level=2,
                )
        writer.add_preproc_endif()
    writer.add_parameter(
        "MaxFramesPerCol", "integer", max_frame_per_col, indent_level=2
    )
    writer.add_parameter(
        "FrameBitsPerRow", "integer", frame_bits_per_row, indent_level=2
    )

    writer.add_parameter_end(indent_level=1)
    writer.add_port_start(indent_level=1)

    ports_around = super_tile.get_ports_around_tile()

    for k, v in ports_around.items():
        if not v:
            continue
        x, y = k.split(",")
        for p_list in v:
            # Skip empty port lists
            if not p_list:
                continue

            writer.add_comment(
                f"Tile_X{x}Y{y}_{p_list[0].wire_direction}",
                on_new_line=True,
                indent_level=1,
            )
            for p in p_list:
                wire = (abs(p.x_offset) + abs(p.y_offset)) * p.wire_count - 1
                writer.add_port_vector(
                    f"Tile_X{x}Y{y}_{p.name}", p.io_direction, wire, indent_level=2
                )
                writer.add_comment(str(p), on_new_line=False)

    # add tile external bel port
    writer.add_comment("Tile IO ports from BELs", on_new_line=True, indent_level=1)
    for i in super_tile.tiles:
        for b in i.bels:
            for p in b.external_input_ports:
                writer.add_port_scalar(p.name, IO.INPUT, indent_level=2)
            for p in b.external_output_ports:
                writer.add_port_scalar(p.name, IO.OUTPUT, indent_level=2)
            for p in b.shared_port:
                if p[0] == "UserCLK":
                    continue
                writer.add_port_scalar(p[0], p[1], indent_level=2)

    # add supertile-level BEL external ports
    if super_tile.bels:
        writer.add_comment("SuperTile BEL IO ports", on_new_line=True, indent_level=1)
        for b in super_tile.bels:
            for p in b.external_input_ports:
                writer.add_port_scalar(p.name, IO.INPUT, indent_level=2)
            for p in b.external_output_ports:
                writer.add_port_scalar(p.name, IO.OUTPUT, indent_level=2)

    st_config_bits = super_tile.total_config_bits

    # add config port
    if config_bit_mode == ConfigBitMode.FRAME_BASED:
        for y, row in enumerate(super_tile.tile_map):
            for x, tile in enumerate(row):
                if tile is None:
                    continue
                if y - 1 < 0 or super_tile.tile_map[y - 1][x] is None:
                    writer.add_port_vector(
                        f"Tile_X{x}Y{y}_FrameStrobe_O",
                        IO.OUTPUT,
                        "MaxFramesPerCol-1",
                        indent_level=2,
                    )
                    writer.add_comment("CONFIG_PORT", on_new_line=False)
                if x - 1 < 0 or super_tile.tile_map[y][x - 1] is None:
                    writer.add_port_vector(
                        f"Tile_X{x}Y{y}_FrameData",
                        IO.INPUT,
                        "FrameBitsPerRow-1",
                        indent_level=2,
                    )
                    writer.add_comment("CONFIG_PORT", on_new_line=False)
                if (
                    y + 1 >= len(super_tile.tile_map)
                    or super_tile.tile_map[y + 1][x] is None
                ):
                    writer.add_port_vector(
                        f"Tile_X{x}Y{y}_FrameStrobe",
                        IO.INPUT,
                        "MaxFramesPerCol-1",
                        indent_level=2,
                    )
                    writer.add_comment("CONFIG_PORT", on_new_line=False)
                if (
                    x + 1 >= len(super_tile.tile_map[y])
                    or super_tile.tile_map[y][x + 1] is None
                ):
                    writer.add_port_vector(
                        f"Tile_X{x}Y{y}_FrameData_O",
                        IO.OUTPUT,
                        "FrameBitsPerRow-1",
                        indent_level=2,
                    )
                    writer.add_comment("CONFIG_PORT", on_new_line=False)

    elif config_bit_mode == ConfigBitMode.FLIPFLOP_CHAIN:
        writer.add_port_scalar("CONFin", IO.INPUT, indent_level=2)
        writer.add_comment("CONFIG_PORT", on_new_line=False)
        writer.add_port_scalar("CONFout", IO.OUTPUT, indent_level=2)
        writer.add_comment("CONFIG_PORT", on_new_line=False)
        writer.add_port_scalar("CONF_CLK", IO.INPUT, indent_level=2)
        writer.add_comment("CONFIG_PORT", on_new_line=False)

    dx, dy = USER_CLK_PREDECESSOR[user_clk_side]
    if not disable_user_clk:
        # A subtile only exposes the clock ports whose partner lies outside
        # the supertile: UserCLKo when no successor, UserCLK when no predecessor.
        for y, row in enumerate(super_tile.tile_map):
            for x, tile in enumerate(row):
                if tile is None:
                    continue
                if grid_at(super_tile.tile_map, x - dx, y - dy) is None:
                    writer.add_port_scalar(
                        f"Tile_X{x}Y{y}_UserCLKo", IO.OUTPUT, indent_level=2
                    )
                if grid_at(super_tile.tile_map, x + dx, y + dy) is None:
                    writer.add_port_scalar(
                        f"Tile_X{x}Y{y}_UserCLK", IO.INPUT, indent_level=2
                    )
    writer.add_port_end()
    writer.add_header_end(f"{super_tile.name}")
    writer.add_design_description_start(f"{super_tile.name}")
    writer.add_new_line()

    if isinstance(writer, VHDLCodeGenerator):
        base_path = Path(writer.out_file_name).parent
        for t in super_tile.tiles:
            # This is only relevant to VHDL code generation,
            # will not affect Verilog code generation
            writer.add_component_declaration_for_file(
                f"{base_path}/{t.name}/{t.name}.vhdl"
            )
        # The wrapper instantiates the supertile-level BELs directly, so declare
        # each BEL's component once (mirroring generate_tile).
        bel_srcs_seen: list = []
        for bel in super_tile.bels:
            if bel.src not in bel_srcs_seen:
                bel_srcs_seen.append(bel.src)
                writer.add_component_declaration_for_file(bel.src)
        # The wrapper also instantiates its own switch matrix and ConfigMem
        # (see below), so VHDL needs their component declarations too - mirroring
        # generate_tile. Guarded by the same conditions as those instantiations.
        if super_tile.supertile_matrix_dir is not None:
            sm_file = base_path / f"{super_tile.name}_switch_matrix.vhdl"
            if not sm_file.exists():
                raise FileNotFoundError(
                    f"Could not find {sm_file.name} in {base_path}. "
                    "Need to run matrix generation first"
                )
            writer.add_component_declaration_for_file(str(sm_file))
        if st_config_bits > 0:
            cm_file = base_path / f"{super_tile.name}_ConfigMem.vhdl"
            if not cm_file.exists():
                raise FileNotFoundError(
                    f"Could not find {cm_file.name} in {base_path}. "
                    "Need to run config_mem generation first"
                )
            writer.add_component_declaration_for_file(str(cm_file))

    # find all internal connections
    internal_connections = super_tile.get_internal_connections()

    # declare internal connections
    writer.add_comment("signal declarations", on_new_line=True)

    # SJUMP signals: one vector per (child tile, SJUMP port) pair
    sjump_ports = super_tile.get_all_sjump_ports()
    if sjump_ports:
        writer.add_comment(
            "SJUMP signals (child tile -> supertile SM)", on_new_line=True
        )
        for lx, ly, p in sjump_ports:
            writer.add_connection_vector(
                f"{super_tile.tile_at(lx, ly).name}_{p.name}",
                f"{p.wire_count}-1",
                indent_level=1,
            )

    # Reverse SJUMP signals: supertile SM -> child tile inputs
    all_input_sjump = super_tile.get_all_input_sjump_ports()
    if all_input_sjump:
        writer.add_comment(
            "SJUMP signals (supertile SM -> child tile)", on_new_line=True
        )
        for lx, ly, p in all_input_sjump:
            writer.add_connection_vector(
                f"{super_tile.tile_at(lx, ly).name}_{p.name}",
                f"{p.wire_count}-1",
                indent_level=1,
            )

    # BEL pin signals bridging the supertile BELs and the switch matrix
    bel_pin_signals = [
        p.name for bel in super_tile.bels for p in bel.input_ports + bel.output_ports
    ]
    if bel_pin_signals:
        writer.add_comment("BEL pin signals (BEL <-> supertile SM)", on_new_line=True)
        for pin in bel_pin_signals:
            writer.add_connection_scalar(pin, indent_level=1)

    for i, x, y in internal_connections:
        if i:
            writer.add_comment(f"Tile_X{x}Y{y}_{i[0].wire_direction}", on_new_line=True)
            for p in i:
                if p.is_output:
                    wire = (abs(p.x_offset) + abs(p.y_offset)) * p.wire_count - 1
                    writer.add_connection_vector(
                        f"Tile_X{x}Y{y}_{p.name}", wire, indent_level=1
                    )
                    writer.add_comment(str(p), on_new_line=False)

    # declare internal connections for frameData, frameStrobe, and UserCLK
    for y, row in enumerate(super_tile.tile_map):
        for x, tile in enumerate(row):
            if tile is None:
                continue
            if (
                0 <= y - 1 < len(super_tile.tile_map)
                and super_tile.tile_map[y - 1][x] is not None
                and config_bit_mode == ConfigBitMode.FRAME_BASED
            ):
                writer.add_connection_vector(
                    f"Tile_X{x}Y{y}_FrameStrobe_O",
                    "MaxFramesPerCol-1",
                    indent_level=1,
                )
            if (
                not disable_user_clk
                and grid_at(super_tile.tile_map, x - dx, y - dy) is not None
            ):
                writer.add_connection_scalar(f"Tile_X{x}Y{y}_UserCLKo", indent_level=1)
            if (
                0 <= x + 1 < len(super_tile.tile_map[y])
                and super_tile.tile_map[y][x + 1] is not None
                and config_bit_mode == ConfigBitMode.FRAME_BASED
            ):
                writer.add_connection_vector(
                    f"Tile_X{x}Y{y}_FrameData_O", "FrameBitsPerRow-1", indent_level=1
                )

            if config_bit_mode == ConfigBitMode.FLIPFLOP_CHAIN:
                writer.add_new_line()
                writer.add_comment(
                    "Internal FlipFLop Chain connections", on_new_line=True
                )
                writer.add_connection_scalar(f"Tile_X{x}Y{y}_CONFout", indent_level=1)

    if st_config_bits > 0:
        writer.add_connection_vector(
            "ST_ConfigBits", f"{st_config_bits}-1", indent_level=1
        )
        writer.add_connection_vector(
            "ST_ConfigBits_N", f"{st_config_bits}-1", indent_level=1
        )

    writer.add_new_line()

    writer.add_logic_start()

    last_confout_wire = "CONFin"

    # Channel name pairs known inside the supertile, to fill in a subtile's NULL
    # channel end the same way the fabric does.
    wire_pairs = [
        (p.source_name, p.destination_name)
        for t in super_tile.tiles
        for p in t.ports_info
        if NULL_PORT_NAME not in (p.source_name, p.destination_name)
    ]

    # pair up the connection for tile instantiation
    for y, row in enumerate(super_tile.tile_map):
        for x, tile in enumerate(row):
            ports_pairs = []
            if tile is None:
                continue

            # Inputs on each side come from the neighbouring subtile's outputs,
            # or from the wrapper port of the same name on the supertile edge.
            for get_ports, ox, oy in (
                (Tile.get_north_ports, 0, 1),
                (Tile.get_east_ports, -1, 0),
                (Tile.get_south_ports, 0, -1),
                (Tile.get_west_ports, 1, 0),
            ):
                nx, ny = x + ox, y + oy
                neighbour = grid_at(super_tile.tile_map, nx, ny)
                if neighbour is None:
                    ports_pairs += [
                        (p.name, f"Tile_X{x}Y{y}_{p.name}")
                        for p in get_ports(tile, IO.INPUT)
                    ]
                    continue
                # Match by the channel's source name, not by position: the
                # subtile CSVs may list the shared channels in a different order.
                outputs = {p.name for p in get_ports(neighbour, IO.OUTPUT)}
                for p in get_ports(tile, IO.INPUT):
                    source, _ = resolve_wire_pair(
                        wire_pairs, p.source_name, p.destination_name
                    )
                    if source not in outputs:
                        raise InvalidSupertileDefinitionError(
                            f"Input {p.name} of subtile {tile.name} at X{x}Y{y} in "
                            f"supertile {super_tile.name} expects {source} from "
                            f"subtile {neighbour.name} at X{nx}Y{ny}, which has no "
                            "such output."
                        )
                    ports_pairs.append((p.name, f"Tile_X{nx}Y{ny}_{source}"))

            for p in (
                tile.get_north_ports(IO.OUTPUT)
                + tile.get_east_ports(IO.OUTPUT)
                + tile.get_south_ports(IO.OUTPUT)
                + tile.get_west_ports(IO.OUTPUT)
            ):
                ports_pairs.append((p.name, f"Tile_X{x}Y{y}_{p.name}"))

            for b in tile.bels:
                for p in b.external_input_ports + b.external_output_ports:
                    ports_pairs.append((p.name, p.name))

                if not disable_user_clk:
                    for p in b.shared_port:
                        if "UserCLK" not in p[0]:
                            ports_pairs.append(("UserCLK", p[0]))

            # connect SJUMP ports to supertile-level signals
            for p in tile.get_sjump_ports():
                ports_pairs.append((p.name, f"{tile.name}_{p.name}"))

            # add clock to tile
            if not disable_user_clk:
                if grid_at(super_tile.tile_map, x + dx, y + dy) is not None:
                    ports_pairs.append(("UserCLK", f"Tile_X{x + dx}Y{y + dy}_UserCLKo"))
                else:
                    ports_pairs.append(("UserCLK", f"Tile_X{x}Y{y}_UserCLK"))
                ports_pairs.append(("UserCLKo", f"Tile_X{x}Y{y}_UserCLKo"))
            if config_bit_mode == ConfigBitMode.FRAME_BASED:
                # add connection for frameData, frameStrobe
                if (
                    0 <= x - 1 < len(super_tile.tile_map[0])
                    and super_tile.tile_map[y][x - 1] is not None
                ):
                    ports_pairs.append(("FrameData", f"Tile_X{x - 1}Y{y}_FrameData_O"))
                else:
                    ports_pairs.append(("FrameData", f"Tile_X{x}Y{y}_FrameData"))

                ports_pairs.append(("FrameData_O", f"Tile_X{x}Y{y}_FrameData_O"))

                if (
                    0 <= y + 1 < len(super_tile.tile_map)
                    and super_tile.tile_map[y + 1][x] is not None
                ):
                    ports_pairs.append(
                        ("FrameStrobe", f"Tile_X{x}Y{y + 1}_FrameStrobe_O")
                    )
                else:
                    ports_pairs.append(("FrameStrobe", f"Tile_X{x}Y{y}_FrameStrobe"))

                ports_pairs.append(("FrameStrobe_O", f"Tile_X{x}Y{y}_FrameStrobe_O"))

            elif config_bit_mode == ConfigBitMode.FLIPFLOP_CHAIN:
                # add connection for CONF_CLK, CONFin and CONFout
                ports_pairs.append(("CONF_CLK", "CONF_CLK"))

                ports_pairs.append(("CONFin", last_confout_wire))

                current_confout = f"Tile_X{x}Y{y}_CONFout"
                ports_pairs.append(("CONFout", current_confout))

                last_confout_wire = current_confout

            emulate_param_pairs = [
                ("Emulate_Bitstream", f"Tile_X{x}Y{y}_Emulate_Bitstream")
            ]

            writer.add_instantiation(
                comp_name=tile.name,
                comp_ins_name=f"Tile_X{x}Y{y}_{tile.name}",
                ports_pairs=ports_pairs,
                emulate_param_pairs=emulate_param_pairs,
            )

    # Instantiate supertile ConfigMem (shares free slots in master tile's frame space)
    if st_config_bits > 0:
        if config_bit_mode == ConfigBitMode.FRAME_BASED:
            mx, my = super_tile.get_master_tile_coords()
            if (
                0 <= mx - 1 < len(super_tile.tile_map[0])
                and super_tile.tile_map[my][mx - 1] is not None
            ):
                cm_frame_data = f"Tile_X{mx - 1}Y{my}_FrameData_O"
            else:
                cm_frame_data = f"Tile_X{mx}Y{my}_FrameData"
            if (
                0 <= my + 1 < len(super_tile.tile_map)
                and super_tile.tile_map[my + 1][mx] is not None
            ):
                cm_frame_strobe = f"Tile_X{mx}Y{my + 1}_FrameStrobe_O"
            else:
                cm_frame_strobe = f"Tile_X{mx}Y{my}_FrameStrobe"
            writer.add_instantiation(
                comp_name=f"{super_tile.name}_ConfigMem",
                comp_ins_name=f"Inst_{super_tile.name}_ConfigMem",
                ports_pairs=[
                    ("FrameData", cm_frame_data),
                    ("FrameStrobe", cm_frame_strobe),
                    ("ConfigBits", f"ST_ConfigBits[{st_config_bits}-1:0]"),
                    ("ConfigBits_N", f"ST_ConfigBits_N[{st_config_bits}-1:0]"),
                ],
                # The supertile config bits live in free slots of the master tile's
                # frame space, so in emulation they are preloaded from the master
                # tile's bitstream parameter (not its own frame shift register).
                emulate_param_pairs=[
                    ("Emulate_Bitstream", f"Tile_X{mx}Y{my}_Emulate_Bitstream")
                ],
            )

        elif config_bit_mode == ConfigBitMode.FLIPFLOP_CHAIN:
            st_confout = f"{super_tile.name}_CONFout"
            writer.add_connection_scalar(st_confout, indent_level=1)

            writer.add_instantiation(
                comp_name=f"{super_tile.name}_ConfigMem",
                comp_ins_name=f"Inst_{super_tile.name}_ConfigMem",
                ports_pairs=[
                    ("CONFin", last_confout_wire),
                    ("CONFout", st_confout),
                    ("CONF_CLK", "CONF_CLK"),
                    ("ConfigBits", f"ST_ConfigBits[{st_config_bits}-1:0]"),
                    ("ConfigBits_N", f"ST_ConfigBits_N[{st_config_bits}-1:0]"),
                ],
            )

            last_confout_wire = st_confout

    # Instantiate supertile switch matrix (if a matrix file was found)
    if super_tile.supertile_matrix_dir is not None:
        sm_ports_pairs = []
        # Connect SJUMP vector signals to SM scalar input ports
        for lx, ly, p in super_tile.get_all_sjump_ports():
            tile_name = super_tile.tile_at(lx, ly).name
            for k in range(p.wire_count):
                sm_ports_pairs.append(
                    (f"{tile_name}_{p.name}{k}", f"{tile_name}_{p.name}[{k}]")
                )
        # SM outputs drive BEL input signals (signals named after the BEL ports)
        for bel in super_tile.bels:
            for p in bel.input_ports:
                sm_ports_pairs.append((p.name, p.name))
        # BEL output signals feed back into the SM (routed to reverse SJUMP wires)
        for bel in super_tile.bels:
            for p in bel.output_ports:
                sm_ports_pairs.append((p.name, p.name))
        # SM outputs also drive reverse SJUMP signals into child tiles
        for _ly, row in enumerate(super_tile.tile_map):
            for _lx, st_tile in enumerate(row):
                if st_tile is None:
                    continue
                for p in st_tile.get_sjump_ports():
                    if p.is_input:
                        tile_name = st_tile.name
                        for k in range(p.wire_count):
                            sm_ports_pairs.append(
                                (
                                    f"{tile_name}_{p.name}{k}",
                                    f"{tile_name}_{p.name}[{k}]",
                                )
                            )
        if super_tile.supertile_matrix_config_bits > 0:
            sm_ports_pairs.append(
                (
                    "ConfigBits",
                    f"ST_ConfigBits[{super_tile.supertile_matrix_config_bits}-1:0]",
                )
            )
            sm_ports_pairs.append(
                (
                    "ConfigBits_N",
                    f"ST_ConfigBits_N[{super_tile.supertile_matrix_config_bits}-1:0]",
                )
            )
        writer.add_instantiation(
            comp_name=f"{super_tile.name}_switch_matrix",
            comp_ins_name=f"Inst_{super_tile.name}_switch_matrix",
            ports_pairs=sm_ports_pairs,
        )

    # Instantiate supertile BELs
    st_bel_config_offset = super_tile.supertile_matrix_config_bits
    for bel in super_tile.bels:
        bel_ports_pairs = []
        # Bus the individual switch-matrix signals into the BEL's vector ports,
        # mirroring the normal-tile BEL instantiation (e.g. .A({A7,...,A0})). The
        # signals {prefix}{port}{i} are the supertile SM outputs / BEL inputs.
        port_dict: defaultdict[str, list[tuple[str, str]]] = defaultdict(list)
        for port_type, bel_ports in bel.ports_vectors.items():
            if port_type in ("external", "internal"):
                for port_name, info in bel_ports.items():
                    _direction, width = info
                    if width > 1:
                        port_dict[port_name] = [
                            (f"{bel.prefix}{port_name}{i}", f"{i}")
                            for i in range(width)
                        ]
                    else:
                        port_dict[port_name] = [
                            (f"{bel.prefix}{port_name}", f"{i}") for i in range(width)
                        ]
        for portname, ports in port_dict.items():
            if len(ports) > 1:
                ports.sort(key=lambda x: int(x[1]))
                concatenated = ", ".join(p for p, _ in ports[::-1])
                bel_ports_pairs.append((portname, f"{{{concatenated}}}"))
            else:
                bel_ports_pairs.append((portname, ports[0][0]))
        if not disable_user_clk and bel.with_user_clk:
            # The supertile wrapper has no bare "UserCLK"; the BEL shares the
            # master tile's clock net (same selection the master tile uses: the
            # chained UserCLKo from its predecessor, or its own UserCLK input).
            mx, my = super_tile.get_master_tile_coords()
            if grid_at(super_tile.tile_map, mx + dx, my + dy) is not None:
                bel_user_clk = f"Tile_X{mx + dx}Y{my + dy}_UserCLKo"
            else:
                bel_user_clk = f"Tile_X{mx}Y{my}_UserCLK"
            bel_ports_pairs.append(("UserCLK", bel_user_clk))
        if bel.config_bit > 0:
            bel_ports_pairs.append(
                (
                    "ConfigBits",
                    f"ST_ConfigBits[{st_bel_config_offset + bel.config_bit}"
                    f"-1:{st_bel_config_offset}]",
                )
            )
        st_bel_config_offset += bel.config_bit
        writer.add_instantiation(
            comp_name=bel.name,
            comp_ins_name=f"Inst_ST_{bel.prefix}{bel.name}",
            ports_pairs=bel_ports_pairs,
        )

    if config_bit_mode == ConfigBitMode.FLIPFLOP_CHAIN:
        writer.add_assign_scalar("CONFout", last_confout_wire)
        writer.add_new_line()

    writer.add_design_description_end()
    writer.write_to_file()
