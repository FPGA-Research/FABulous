"""Top-level wrapper generation module.

This module provides functionality to generate the top-level wrapper for FPGA fabrics.
The wrapper includes external I/O connections, configuration interfaces, and optional
BRAM instances. It handles proper port vectorization and grouping for clean top-level
interfaces.
"""

import re
from pathlib import Path

from loguru import logger

from fabulous.custom_exception import InvalidFabricDefinitionError
from fabulous.fabric_cad.gen_bitstream_spec import border_rows_have_config_bits
from fabulous.fabric_definition.define import IO, ConfigBitMode
from fabulous.fabric_definition.fabric import Fabric
from fabulous.fabric_generator.code_generator.code_generator import CodeGenerator
from fabulous.fabric_generator.code_generator.code_generator_verilog import (
    VerilogCodeGenerator,
)
from fabulous.fabric_generator.code_generator.code_generator_vhdl import (
    VHDLCodeGenerator,
)
from fabulous.fabric_generator.gen_fabric.gen_fabric import iter_super_tile_anchors


def generate_top_wrapper(writer: CodeGenerator, fabric: Fabric) -> None:
    """Generate the top wrapper of the fabric.

    This includes features that are not located inside the fabric such as BRAM.
    """
    if fabric.config_bit_mode == ConfigBitMode.FLIPFLOP_CHAIN:
        logger.info("Notice: Top wrapper generation is skipped for FlipFlopChain mode.")
        return

    def split_port(p: str) -> tuple[tuple[int, int], tuple[int, ...], str]:
        """Parse and split a port name into components for sorting and grouping.

        Extracts tile coordinates, port indices, and base name from a port string.
        This enables proper vectorization and ordering of external ports in the
        top-level wrapper.

        Parameters
        ----------
        p : str
            Port name in format "Tile_X{x}Y{y}_{port_name}{indices}"

        Returns
        -------
        tuple[tuple[int, int], tuple[int, ...], str]
            A tuple containing:
            - (y, x): Tile coordinates (y is negated for reverse sorting)
            - indices: Tuple of numeric indices extracted from port name
            - basename: Base port name without coordinates and indices

        Raises
        ------
        ValueError
            If the port name does not match the expected format.

        Examples
        --------
        >>> split_port("Tile_X9Y6_RAM2FAB_D1_I0")
        ((-6, 9), (1, 0), "RAM2FAB_D_I")
        """
        if m := re.match(r"Tile_X(\d+)Y(\d+)_(.*)", p):
            x = int(m.group(1))
            y = int(m.group(2))
            port = m.group(3)
        else:
            raise ValueError(f"Invalid port format: {p}")

        basename = ""
        numbuf = ""
        indices = []
        got_split = False
        for ch in port:
            if ch.isnumeric() and got_split:
                numbuf += ch
            else:
                if ch == "_":
                    # this way we treat the 2 in RAM2FAB as part of the name,
                    # rather than an index
                    got_split = True
                if numbuf != "":
                    indices.append(int(numbuf))
                basename += ch

        if numbuf != "":
            indices.append(int(numbuf))

        # some backwards compat
        basename = basename.removesuffix("_bit")
        # top level IO has A and B parts combined and reverse order
        if len(basename) == 7 and basename[1:] in ("_I_top", "_O_top", "_T_top"):
            if basename[0] not in "ABCDEFGH":
                raise ValueError(
                    f"Top IO port {basename!r} must start with a letter A to H"
                )
            indices.append(-(ord(basename[0]) - ord("A")))
            basename = basename[2:]

        # Y is in reverse order
        return ((-y, x), tuple(indices), basename)

    # determine external ports so we can group them
    external_ports = []
    port_groups = dict()
    for y, row in enumerate(fabric.tile):
        for x, tile in enumerate(row):
            if tile is not None:
                for bel in tile.bels:
                    for p in bel.external_input_ports:
                        external_ports.append((IO.INPUT, f"Tile_X{x}Y{y}_{p.name}"))
                    for p in bel.external_output_ports:
                        external_ports.append((IO.OUTPUT, f"Tile_X{x}Y{y}_{p.name}"))
    # supertile-level BEL external ports, named at the wrapper anchor so they
    # match the eFPGA module's top-level ports.
    for ax, ay, super_tile in iter_super_tile_anchors(fabric):
        for bel in super_tile.bels:
            for p in bel.external_input_ports:
                external_ports.append((IO.INPUT, f"Tile_X{ax}Y{ay}_{p.name}"))
            for p in bel.external_output_ports:
                external_ports.append((IO.OUTPUT, f"Tile_X{ax}Y{ay}_{p.name}"))
    for iodir, name in external_ports:
        _yx, _indices, port = split_port(name)
        if port not in port_groups:
            port_groups[port] = (iodir, [])
        port_groups[port][1].append(name)
    # sort port groups according to vectorisation order
    for _name, g in port_groups.items():
        g[1].sort(key=lambda x: split_port(x))

    # header
    number_of_rows = fabric.number_of_rows - 2
    # The bitstream only has data words for the border rows if they hold config bits
    include_border_rows = border_rows_have_config_bits(fabric)
    config_rows = fabric.number_of_rows if include_border_rows else number_of_rows
    # The highest row select value means that no row is selected
    max_config_rows = 2**fabric.row_select_width - 2
    if config_rows > max_config_rows:
        raise InvalidFabricDefinitionError(
            f"{fabric.name} has configuration bits in its top or bottom row, which "
            f"limits it to {max_config_rows} rows, but it has {fabric.number_of_rows}."
        )
    number_of_columns = fabric.number_of_columns
    writer.add_header(f"{fabric.name}_top")
    writer.add_parameter_start(indent_level=1)
    writer.add_parameter("include_eFPGA", "integer", 1, indent_level=2)
    writer.add_parameter("NumberOfRows", "integer", config_rows, indent_level=2)
    writer.add_parameter(
        "NumberOfCols", "integer", fabric.number_of_columns, indent_level=2
    )
    writer.add_parameter(
        "FrameBitsPerRow", "integer", fabric.frame_bits_per_row, indent_level=2
    )
    writer.add_parameter(
        "MaxFramesPerCol", "integer", fabric.max_frames_per_col, indent_level=2
    )
    writer.add_parameter("desync_flag", "integer", fabric.desync_flag, indent_level=2)
    writer.add_parameter(
        "FrameSelectWidth", "integer", fabric.frame_select_width, indent_level=2
    )
    writer.add_parameter(
        "RowSelectWidth", "integer", fabric.row_select_width, indent_level=2
    )
    writer.add_parameter_end(indent_level=1)
    writer.add_port_start(indent_level=1)

    writer.add_comment("External IO port", on_new_line=True, indent_level=2)
    for name, group in sorted(port_groups.items(), key=lambda x: x[0]):
        if fabric.number_of_brams > 0 and ("RAM2FAB" in name or "FAB2RAM" in name):
            continue
        writer.add_port_vector(name, group[0], len(group[1]) - 1, indent_level=2)
    writer.add_comment("Config related ports", on_new_line=True, indent_level=2)
    writer.add_port_scalar("CLK", IO.INPUT, indent_level=2)
    writer.add_port_scalar("resetn", IO.INPUT, indent_level=2)
    writer.add_port_scalar("SelfWriteStrobe", IO.INPUT, indent_level=2)
    writer.add_port_vector(
        "SelfWriteData", IO.INPUT, fabric.frame_bits_per_row - 1, indent_level=2
    )
    writer.add_port_scalar("Rx", IO.INPUT, indent_level=2)
    writer.add_port_scalar("ComActive", IO.OUTPUT, indent_level=2)
    writer.add_port_scalar("ReceiveLED", IO.OUTPUT, indent_level=2)
    writer.add_port_scalar("s_clk", IO.INPUT, indent_level=2)
    writer.add_port_scalar("s_data", IO.INPUT, indent_level=2)
    writer.add_port_end()
    writer.add_header_end(f"{fabric.name}_top")
    writer.add_design_description_start(f"{fabric.name}_top")

    # all the wires/connection with in the design
    if "RAM2FAB_D_I" in port_groups and fabric.number_of_brams > 0:
        writer.add_comment("BlockRAM ports", on_new_line=True)
        writer.add_new_line()
        writer.add_connection_vector("RAM2FAB_D_I", f"{number_of_rows * 4 * 4}-1")
        writer.add_connection_vector("FAB2RAM_D_O", f"{number_of_rows * 4 * 4}-1")
        writer.add_connection_vector("FAB2RAM_A_O", f"{number_of_rows * 4 * 2}-1")
        writer.add_connection_vector("FAB2RAM_C_O", f"{number_of_rows * 4}-1")

    writer.add_new_line()
    writer.add_comment("Signal declarations", on_new_line=True)
    writer.add_connection_vector("FrameRegister", "(NumberOfRows*FrameBitsPerRow)-1")
    writer.add_connection_vector("FrameSelect", "(MaxFramesPerCol*NumberOfCols)-1")
    if include_border_rows:
        writer.add_connection_vector("FrameData", "(FrameBitsPerRow*NumberOfRows)-1")
    else:
        writer.add_connection_vector(
            "FrameData", "(FrameBitsPerRow*(NumberOfRows+2))-1"
        )
    writer.add_connection_vector("FrameAddressRegister", "FrameBitsPerRow-1")
    writer.add_connection_scalar("LongFrameStrobe")
    writer.add_connection_vector("LocalWriteData", 31)
    writer.add_connection_scalar("LocalWriteStrobe")
    writer.add_connection_vector("RowSelect", "RowSelectWidth-1")

    if isinstance(writer, VHDLCodeGenerator):
        base_path = Path(writer.out_file_name).parent
        if not (base_path / "Frame_Data_Reg.vhdl").exists():
            raise FileExistsError(
                "Frame_Data_Reg.vhdl not found in the 'Fabric' directory."
            )
        if not (base_path / "Frame_Select.vhdl").exists():
            raise FileExistsError(
                "Frame_Select.vhdl not found in the 'Fabric' directory."
            )
        if not (base_path / "eFPGA_Config.vhdl").exists():
            raise FileExistsError("Config.vhdl not found in the 'Fabric' directory.")
        if not (base_path / f"{fabric.name}.vhdl").exists():
            raise FileExistsError(
                f"{fabric.name}.vhdl not found in the 'Fabric' directory, "
                f"need to generate the {fabric.name} first."
            )
        if not (base_path / "BlockRAM_1KB.vhdl").exists():
            raise FileExistsError(
                "BlockRAM_1KB.vhdl not found in the 'Fabric' directory."
            )
        writer.add_component_declaration_for_file(f"{base_path}/Frame_Data_Reg.vhdl")
        writer.add_component_declaration_for_file(f"{base_path}/Frame_Select.vhdl")
        writer.add_component_declaration_for_file(f"{base_path}/eFPGA_Config.vhdl")
        writer.add_component_declaration_for_file(f"{base_path}/{fabric.name}.vhdl")
        writer.add_component_declaration_for_file(f"{base_path}/BlockRAM_1KB.vhdl")

    writer.add_logic_start()

    if isinstance(writer, VerilogCodeGenerator):
        writer.add_preproc_if_not_def("EMULATION")

    # the config module
    writer.add_new_line()
    writer.add_instantiation(
        comp_name="eFPGA_Config",
        comp_ins_name="eFPGA_Config_inst",
        ports_pairs=[
            ("CLK", "CLK"),
            ("resetn", "resetn"),
            ("Rx", "Rx"),
            ("ComActive", "ComActive"),
            ("ReceiveLED", "ReceiveLED"),
            ("s_clk", "s_clk"),
            ("s_data", "s_data"),
            ("SelfWriteData", "SelfWriteData"),
            ("SelfWriteStrobe", "SelfWriteStrobe"),
            ("ConfigWriteData", "LocalWriteData"),
            ("ConfigWriteStrobe", "LocalWriteStrobe"),
            ("FrameAddressRegister", "FrameAddressRegister"),
            ("LongFrameStrobe", "LongFrameStrobe"),
            ("RowSelect", "RowSelect"),
        ],
        param_pairs=[
            ("RowSelectWidth", "RowSelectWidth"),
            ("NumberOfRows", "NumberOfRows"),
            ("desync_flag", "desync_flag"),
            ("FrameBitsPerRow", "FrameBitsPerRow"),
        ],
    )
    writer.add_new_line()

    # the frame data reg module
    for row in range(config_rows):
        writer.add_instantiation(
            comp_name="Frame_Data_Reg",
            comp_ins_name=f"inst_Frame_Data_Reg_{row}",
            ports_pairs=[
                ("FrameData_I", "LocalWriteData"),
                (
                    "FrameData_O",
                    f"FrameRegister[{row}*FrameBitsPerRow+FrameBitsPerRow-1:{row}*FrameBitsPerRow]",
                ),
                ("RowSelect", "RowSelect"),
                ("CLK", "CLK"),
            ],
            param_pairs=[
                ("FrameBitsPerRow", "FrameBitsPerRow"),
                ("RowSelectWidth", "RowSelectWidth"),
                ("Row", str(row + 1)),
            ],
        )
    writer.add_new_line()

    # the frame select module
    for col in range(number_of_columns):
        writer.add_instantiation(
            comp_name="Frame_Select",
            comp_ins_name=f"inst_Frame_Select_{col}",
            ports_pairs=[
                ("FrameStrobe_I", "FrameAddressRegister[MaxFramesPerCol-1:0]"),
                (
                    "FrameStrobe_O",
                    f"FrameSelect[{col}*MaxFramesPerCol+MaxFramesPerCol-1:{col}*MaxFramesPerCol]",
                ),
                (
                    "FrameSelect",
                    "FrameAddressRegister[FrameBitsPerRow-1:FrameBitsPerRow-FrameSelectWidth]",
                ),
                ("FrameStrobe", "LongFrameStrobe"),
            ],
            param_pairs=[
                ("MaxFramesPerCol", "MaxFramesPerCol"),
                ("FrameSelectWidth", "FrameSelectWidth"),
                ("Col", str(col)),
            ],
        )
    writer.add_new_line()

    if isinstance(writer, VerilogCodeGenerator):
        writer.add_preproc_endif()

    # the fabric module
    port_list = []
    signal = []

    # external ports (IO, config access, BRAM, etc)
    for name, group in sorted(port_groups.items(), key=lambda x: x[0]):
        for i, sig in enumerate(group[1]):
            port_list.append(sig)
            signal.append(f"{name}[{i}]")

    port_list.append("UserCLK")
    signal.append("CLK")

    port_list.append("FrameData")
    signal.append("FrameData")

    port_list.append("FrameStrobe")
    signal.append("FrameSelect")

    writer.add_instantiation(
        comp_name=fabric.name,
        comp_ins_name=f"{fabric.name}_inst",
        ports_pairs=list(zip(port_list, signal, strict=True)),
    )

    writer.add_new_line()

    # the BRAM module
    if "RAM2FAB_D_I" in port_groups and fabric.number_of_brams > 0:
        data_cap = int((number_of_rows * 4 * 4) / (fabric.number_of_brams - 1))
        addr_cap = int((number_of_rows * 4 * 2) / (fabric.number_of_brams - 1))
        config_cap = int((number_of_rows * 4) / (fabric.number_of_brams - 1))
        for i in range(fabric.number_of_brams - 1):
            ports_pairs = [
                ("clk", "CLK"),
                ("rd_addr", f"FAB2RAM_A_O[{addr_cap * i + 8 - 1}:{addr_cap * i}]"),
                ("rd_data", f"RAM2FAB_D_I[{data_cap * i + 32 - 1}:{data_cap * i}]"),
                (
                    "wr_addr",
                    f"FAB2RAM_A_O[{addr_cap * i + 16 - 1}:{addr_cap * i + 8}]",
                ),
                ("wr_data", f"FAB2RAM_D_O[{data_cap * i + 32 - 1}:{data_cap * i}]"),
                ("C0", f"FAB2RAM_C_O[{config_cap * i}]"),
                ("C1", f"FAB2RAM_C_O[{config_cap * i + 1}]"),
                ("C2", f"FAB2RAM_C_O[{config_cap * i + 2}]"),
                ("C3", f"FAB2RAM_C_O[{config_cap * i + 3}]"),
                ("C4", f"FAB2RAM_C_O[{config_cap * i + 4}]"),
                ("C5", f"FAB2RAM_C_O[{config_cap * i + 5}]"),
            ]
            writer.add_instantiation(
                comp_name="BlockRAM_1KB",
                comp_ins_name=f"Inst_BlockRAM_{i}",
                ports_pairs=ports_pairs,
            )
    if include_border_rows:
        writer.add_assign_scalar("FrameData", "FrameRegister")
    elif isinstance(writer, VHDLCodeGenerator):
        writer.add_assign_scalar(
            "FrameData", ['X"12345678"', "FrameRegister", 'X"12345678"']
        )
    else:
        writer.add_assign_scalar(
            "FrameData", ["32'h12345678", "FrameRegister", "32'h12345678"]
        )
    writer.add_design_description_end()
    writer.write_to_file()
