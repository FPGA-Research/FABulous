"""Switch matrix generation module for FABulous FPGA tiles.

This module generates RTL code for configurable switch matrices within FPGA tiles.
Switch matrices handle the routing of signals between tile ports, BEL inputs/outputs,
and jump wires. The module supports various configuration modes and multiplexer styles.

Key features:
- CSV and list file parsing for switch matrix configurations
- Support for custom and generic multiplexer implementations
- Configuration bit calculation and management
- Debug signal generation for switch matrix analysis
- Multiple configuration modes (FlipFlop chain, Frame-based)
"""

from loguru import logger

from fabulous.fabric_definition.define import (
    IO,
    SWITCH_MATRIX_CONSTANTS,
    Direction,
    MultiplexerStyle,
)
from fabulous.fabric_definition.port import TilePort
from fabulous.fabric_definition.supertile import SuperTile
from fabulous.fabric_definition.tile import Tile
from fabulous.fabric_generator.code_generator.code_generator import CodeGenerator
from fabulous.fabric_generator.code_generator.code_generator_VHDL import (
    VHDLCodeGenerator,
)


def _unconnected_port_diagnostic(ports: list[TilePort], port_name: str) -> str:
    """Explain an unconnected switch matrix port caused by NULL-wire expansion.

    A NULL-terminated spanning wire expands to `wires x distance` nested
    wires (see `TilePort.expand_port_info_by_name`). When the switch matrix leaves some
    of those nested wires unconnected, the bare wire name is unhelpful, so this
    traces the wire back to its originating port and explains the expansion.

    Parameters
    ----------
    ports : list[TilePort]
        The ports of the tile whose switch matrix is being generated.
    port_name : str
        The expanded wire name that has no connections.

    Returns
    -------
    str
        A diagnostic message to append to the base error, or an empty string
        when `port_name` is not a nested wire of a NULL-terminated spanning
        wire.
    """
    for port in ports:
        expanded = port.expand_port_info_by_name()
        if port_name not in expanded:
            continue
        distance = abs(port.x_offset) + abs(port.y_offset)
        is_null_terminated = (
            port.source_name == "NULL" or port.destination_name == "NULL"
        )
        if not (is_null_terminated and distance > 1):
            return ""
        return (
            f"\n  '{port_name}' is one of {len(expanded)} nested wires expanded "
            f"from wire spec '{port.name}' (wires={port.wire_count}, "
            f"distance={distance}). A NULL-terminated wire connects all nested "
            f"wires: wires x distance = {port.wire_count} x {distance} = "
            f"{len(expanded)} ({expanded[0]}..{expanded[-1]}). The switch matrix "
            f"connects fewer than {len(expanded)} of them. Either connect all "
            f"{len(expanded)} nested wires, or name both ends of the wire "
            f"(instead of NULL) for a direct {port.wire_count}-wire "
            "point-to-point bus."
        )
    return ""


def gen_tile_switch_matrix(
    writer: CodeGenerator,
    tile: Tile,
    switch_matrix_debug_signal: bool,
    multiplexer_style: MultiplexerStyle = MultiplexerStyle.CUSTOM,
    default_pip_delay: int = 80,
) -> None:
    """Generate the RTL code for the tile switch matrix.

    The switch matrix is read straight from the tile's already-canonical
    `tile.switch_matrix.connections` (built once when the fabric was parsed);
    no CSV is written or re-read here. A tile whose matrix is hand-written HDL
    is skipped - it supplies its own switch matrix module.

    Parameters
    ----------
    writer : CodeGenerator
        The code generator instance for RTL output
    tile : Tile
        The tile object containing BELs and port information
    switch_matrix_debug_signal : bool
        Whether to generate debug signals for the switch matrix.
    multiplexer_style : MultiplexerStyle
        The multiplexer style used to implement switch-matrix muxes.
    default_pip_delay : int
        Per-mux delay (ps) emitted on assign statements in the switch matrix.

    Raises
    ------
    ValueError
        If any port in the switch matrix is not connected to anything.
    """
    if tile.switch_matrix.matrix_file.suffix in (".v", ".sv", ".vhdl", ".vhd"):
        logger.info(
            f"{tile.name} provides a hand-written switch matrix HDL; "
            "skipping matrix generation."
        )
        return

    # Unconnected outputs are checked here (not at parse) because tile ports are
    # only final after fabric assembly; the switch matrix connections are read
    # once but the port set backing the diagnostic changes.
    connections = tile.switch_matrix.connections
    for port_name in connections:
        if not connections[port_name]:
            hint = _unconnected_port_diagnostic(tile.ports_info, port_name)
            raise ValueError(f"{port_name} not connected to anything!{hint}")
    no_config_bits = tile.switch_matrix.no_config_bits

    # we pass the NumberOfConfigBits as a comment in the beginning of the file.
    # This simplifies it to generate the configuration port only if needed later when
    # building the fabric where we are only working with the VHDL files

    # Generate header
    writer.add_comment(f"NumberOfConfigBits: {no_config_bits}")
    writer.add_header(f"{tile.name}_switch_matrix")
    if no_config_bits > 0:
        writer.add_parameter_start(indent_level=1)
        writer.add_parameter("NoConfigBits", "integer", no_config_bits, indent_level=2)
        writer.add_parameter_end(indent_level=1)
    writer.add_port_start(indent_level=1)

    # normal wire input (excludes JUMP and SJUMP which are handled separately)
    for i in tile.ports_info:
        if i.wire_direction not in (Direction.JUMP, Direction.SJUMP) and i.is_input:
            for p in i.expand_port_info_by_name():
                writer.add_port_scalar(p, IO.INPUT, indent_level=2)

    # bel wire input
    for b in tile.bels:
        for p in b.output_ports:
            writer.add_port_scalar(p.name, IO.INPUT, indent_level=2)

    # jump wire input
    for i in tile.ports_info:
        if i.wire_direction == Direction.JUMP and i.is_input:
            for p in i.expand_port_info_by_name():
                writer.add_port_scalar(p, IO.INPUT, indent_level=2)

    # normal wire output (excludes JUMP and SJUMP which are handled separately)
    for i in tile.ports_info:
        if i.wire_direction not in (Direction.JUMP, Direction.SJUMP) and i.is_output:
            for p in i.expand_port_info_by_name():
                writer.add_port_scalar(p, IO.OUTPUT, indent_level=2)

    # bel wire output
    for b in tile.bels:
        for p in b.input_ports:
            writer.add_port_scalar(p.name, IO.OUTPUT, indent_level=2)

    # jump wire output
    for i in tile.ports_info:
        if i.wire_direction == Direction.JUMP and i.is_output:
            for p in i.expand_port_info_by_name():
                writer.add_port_scalar(p, IO.OUTPUT, indent_level=2)

    # sjump wire output - SM drives OUTPUT signals exiting to supertile SM
    for i in tile.ports_info:
        if i.wire_direction == Direction.SJUMP and i.is_output:
            for p in i.expand_port_info_by_name():
                writer.add_port_scalar(p, IO.OUTPUT, indent_level=2)

    # sjump wire input - SM receives INPUT signals arriving from supertile SM
    for i in tile.ports_info:
        if i.wire_direction == Direction.SJUMP and i.is_input:
            for p in i.expand_port_info_by_name():
                writer.add_port_scalar(p, IO.INPUT, indent_level=2)

    writer.add_comment("global", on_new_line=True)
    if no_config_bits > 0:
        writer.add_port_vector("ConfigBits", IO.INPUT, "NoConfigBits-1", indent_level=2)
        writer.add_port_vector(
            "ConfigBits_N", IO.INPUT, "NoConfigBits-1", indent_level=2
        )
    writer.add_port_end()
    writer.add_header_end(f"{tile.name}_switch_matrix")
    writer.add_design_description_start(f"{tile.name}_switch_matrix")
    _gen_switch_matrix_body(
        writer,
        tile.name,
        connections,
        multiplexer_style,
        default_pip_delay,
        switch_matrix_debug_signal,
    )


def _gen_switch_matrix_body(
    writer: CodeGenerator,
    name: str,
    connections: dict[str, list[str]],
    multiplexer_style: MultiplexerStyle,
    default_pip_delay: int,
    switch_matrix_debug_signal: bool,
) -> None:
    """Emit the body of a switch matrix module (constants, signals, mux logic).

    Called after the port list has been written. Handles constant declarations,
    signal declarations, mux instantiation, optional debug signals, and the
    closing `add_design_description_end` / `write_to_file` calls.

    Parameters
    ----------
    writer : CodeGenerator
        Code generator instance for RTL output.
    name : str
        Module/tile name used in log messages.
    connections : dict[str, list[str]]
        Mapping from sink port name to list of source port names.
    multiplexer_style : MultiplexerStyle
        Custom or generic multiplexer implementation.
    default_pip_delay : int
        Per-mux delay (ps) emitted on assign statements.
    switch_matrix_debug_signal : bool
        Whether to generate debug signals.

    Raises
    ------
    ValueError
        If an output has no sources, or a number of sources that is not a power of
        two.
    """
    # constant declaration - provides '0'/'1' as padding inputs to muxes
    vhdl = isinstance(writer, VHDLCodeGenerator)
    for const in SWITCH_MATRIX_CONSTANTS:
        if const.startswith("GND"):
            writer.add_constant(const, "0" if vhdl else "1'b0")
        else:
            writer.add_constant(const, "1" if vhdl else "1'b1")
    writer.add_new_line()

    # signal declaration - one input-concat vector per multi-input mux
    for port_name in connections:
        if len(connections[port_name]) > 1:
            writer.add_connection_vector(
                f"{port_name}_input", f"{len(connections[port_name])}-1"
            )

    ### SwitchMatrixDebugSignals ### SwitchMatrixDebugSignals ###
    if switch_matrix_debug_signal:
        writer.add_new_line()
        for port_name in connections:
            mux_size = len(connections[port_name])
            if mux_size >= 2:
                padded_mux_size = 2 ** (mux_size - 1).bit_length() - 1
                writer.add_connection_vector(
                    f"DEBUG_select_{port_name}",
                    f"{padded_mux_size.bit_length() - 1}",
                )
    writer.add_comment(
        "The configuration bits (if any) are just a long shift register",
        on_new_line=True,
    )
    writer.add_comment(
        "This shift register is padded to an even number of flops/latches",
        on_new_line=True,
    )

    writer.add_logic_start()

    # the switch matrix implementation
    # we use the following variable to count the configuration bits of a
    # long shift register which actually holds the switch matrix configuration
    config_bitstream_position = 0
    for port_name in connections:
        mux_size = len(connections[port_name])
        if mux_size == 0:
            raise ValueError(
                f"Switch matrix output {port_name} in {name} has no sources. "
                "Connect it to GND0 or VCC0."
            )
        if mux_size & (mux_size - 1):
            padded = 2 ** (mux_size - 1).bit_length()
            raise ValueError(
                f"Switch matrix output {port_name} in {name} has {mux_size} sources, "
                f"so a MUX-{padded} would leave {padded - mux_size} inputs unused. "
                f"Pad its sources in the .list file with GND0 or VCC0 to {padded}."
            )
        writer.add_comment(
            f"switch matrix multiplexer {port_name} MUX-{mux_size}", on_new_line=True
        )
        if mux_size == 1:
            if connections[port_name][0] == "0":
                writer.add_assign_scalar(port_name, "0")
            elif connections[port_name][0] == "1":
                writer.add_assign_scalar(port_name, "1")
            else:
                writer.add_assign_scalar(
                    port_name,
                    connections[port_name][0],
                    delay=default_pip_delay,
                )
            writer.add_new_line()
        elif mux_size >= 2:
            padded_mux_size = 2 ** (mux_size - 1).bit_length()
            mux_component_name = f"cus_mux{padded_mux_size}1"

            ports_pairs = []
            for start in range(mux_size):
                ports_pairs.append((f"A{start}", f"{port_name}_input[{start}]"))

            if multiplexer_style == MultiplexerStyle.CUSTOM:
                if padded_mux_size == 2:
                    ports_pairs.append(
                        ("S", f"ConfigBits[{config_bitstream_position}+0]")
                    )
                else:
                    for i in range(padded_mux_size.bit_length() - 1):
                        ports_pairs.append(
                            (f"S{i}", f"ConfigBits[{config_bitstream_position}+{i}]")
                        )
                        ports_pairs.append(
                            (
                                f"S{i}N",
                                f"ConfigBits_N[{config_bitstream_position}+{i}]",
                            )
                        )

            ports_pairs.append(("X", f"{port_name}"))

            # Drive the mux input vector for both mux styles.
            writer.add_assign_scalar(
                f"{port_name}_input",
                connections[port_name][::-1],
                delay=default_pip_delay,
            )

            if multiplexer_style == MultiplexerStyle.CUSTOM:
                writer.add_instantiation(
                    comp_name=mux_component_name,
                    comp_ins_name=f"inst_{mux_component_name}_{port_name}",
                    ports_pairs=ports_pairs,
                )
                if mux_size not in (2, 4, 8, 16):
                    logger.warning(
                        f"creating a MUX-{mux_size} for port {port_name} using "
                        f"MUX-{mux_size} in switch matrix for {name}"
                    )
            else:
                # generic multiplexer: select the input behaviorally so it
                # synthesises to standard cells. The writer emits the indexing
                # in language-correct syntax for Verilog and VHDL.
                select_width = padded_mux_size.bit_length() - 1
                writer.add_mux_assign(
                    port_name,
                    f"{port_name}_input",
                    "ConfigBits",
                    config_bitstream_position,
                    select_width,
                    delay=default_pip_delay,
                )

            config_bitstream_position += padded_mux_size.bit_length() - 1

    if switch_matrix_debug_signal:
        logger.info(f"Generate debug signals for switch matrix in {name}")
        writer.add_new_line()
        config_bitstream_position = 0
        old_config_bitstream_position = 0
        for port_name in connections:
            mux_size = len(connections[port_name])
            if mux_size >= 2:
                padded_mux_size = 2 ** (mux_size - 1).bit_length()
                config_bitstream_position += padded_mux_size.bit_length() - 1
                writer.add_assign_vector(
                    f"DEBUG_select_{port_name:<15}",
                    "ConfigBits",
                    f"{config_bitstream_position - 1}",
                    old_config_bitstream_position,
                )
                old_config_bitstream_position = config_bitstream_position
    ### SwitchMatrixDebugSignals ### SwitchMatrixDebugSignals ###

    writer.add_design_description_end()
    writer.write_to_file()


def gen_super_tile_switch_matrix(
    writer: CodeGenerator,
    super_tile: SuperTile,
    multiplexer_style: MultiplexerStyle = MultiplexerStyle.CUSTOM,
    default_pip_delay: int = 80,
) -> None:
    """Generate the switch matrix RTL for a supertile.

    The supertile switch matrix routes SJUMP output signals from child tiles to
    the input ports of supertile-level BELs. Its connectivity is described by
    `super_tile.supertile_matrix_dir` (a `.list` or `.csv` file using the same
    format as tile switch matrices).

    Parameters
    ----------
    writer : CodeGenerator
        Code generator instance for RTL output.
    super_tile : SuperTile
        The supertile whose BELs and SJUMP ports drive this matrix.
    multiplexer_style : MultiplexerStyle
        Custom or generic multiplexer implementation.
    default_pip_delay : int
        Default PIP delay value for timing annotation.
    """
    if super_tile.switch_matrix is None:
        return

    no_config_bits = super_tile.switch_matrix.no_config_bits
    module_name = f"{super_tile.name}_switch_matrix"

    # Connectivity (destination -> [sources]) held on the supertile.
    connections = super_tile.switch_matrix.connections

    writer.add_comment(f"NumberOfConfigBits: {no_config_bits}")
    writer.add_header(module_name)
    if no_config_bits > 0:
        writer.add_parameter_start(indent_level=1)
        writer.add_parameter("NoConfigBits", "integer", no_config_bits, indent_level=2)
        writer.add_parameter_end(indent_level=1)
    writer.add_port_start(indent_level=1)

    # Inputs: SJUMP OUTPUT signals from each child tile ({tileName}_{portName}{i})
    all_sjump_ports = super_tile.get_all_sjump_ports()
    if all_sjump_ports:
        writer.add_comment("SJUMP inputs from child tiles", on_new_line=True)
        for lx, ly, p in all_sjump_ports:
            tile_name = super_tile.tile_at(lx, ly).name
            for k in range(p.wire_count):
                writer.add_port_scalar(
                    f"{tile_name}_{p.name}{k}", IO.INPUT, indent_level=2
                )

    # Outputs: input ports of supertile BELs (SM drives BEL inputs)
    if super_tile.bels:
        writer.add_comment("BEL input ports (SM outputs)", on_new_line=True)
    for bel in super_tile.bels:
        for p in bel.input_ports:
            writer.add_port_scalar(p.name, IO.OUTPUT, indent_level=2)

    # Inputs: output ports of supertile BELs (SM routes them back to child tiles)
    if any(bel.output_ports for bel in super_tile.bels):
        writer.add_comment("BEL output ports (SM inputs)", on_new_line=True)
    for bel in super_tile.bels:
        for p in bel.output_ports:
            writer.add_port_scalar(p.name, IO.INPUT, indent_level=2)

    # Outputs: reverse SJUMP signals driven back into child tiles
    all_input_sjump = super_tile.get_all_input_sjump_ports()
    if all_input_sjump:
        writer.add_comment("Reverse SJUMP outputs (SM -> child tile)", on_new_line=True)
        for lx, ly, p in all_input_sjump:
            tile_name = super_tile.tile_at(lx, ly).name
            for k in range(p.wire_count):
                writer.add_port_scalar(
                    f"{tile_name}_{p.name}{k}", IO.OUTPUT, indent_level=2
                )

    writer.add_comment("global", on_new_line=True)
    if no_config_bits > 0:
        writer.add_port_vector("ConfigBits", IO.INPUT, "NoConfigBits-1", indent_level=2)
        writer.add_port_vector(
            "ConfigBits_N", IO.INPUT, "NoConfigBits-1", indent_level=2
        )
    writer.add_port_end()
    writer.add_header_end(module_name)
    writer.add_design_description_start(module_name)
    _gen_switch_matrix_body(
        writer,
        super_tile.name,
        connections,
        multiplexer_style,
        default_pip_delay,
        switch_matrix_debug_signal=False,
    )
