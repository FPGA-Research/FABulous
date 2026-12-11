"""The Verilog code generator."""

import re
from pathlib import Path

from fabulous.fabric_definition.define import IO, HDLType
from fabulous.fabric_generator.code_generator.code_generator import CodeGenerator


class VerilogCodeGenerator(CodeGenerator):
    """The writer class for generating Verilog code."""

    hdl_type = HDLType.VERILOG
    file_extension = ".v"

    def add_comment(
        self,
        comment: str,
        on_new_line: bool = False,
        end: str = "",
        indent_level: int = 0,
    ) -> None:
        """Add a Verilog comment to the generated code.

        Args:
            comment: The comment text to add
            on_new_line: Whether to add the comment on a new line
            end: Additional text to append at the end
            indent_level: The indentation level for the comment
        """
        if on_new_line:
            self._add("")
        if self._content:
            self._content[-1] += f"{' ':<{indent_level * 4}}" + f"//{comment}{end}"
        else:
            self._add(f"{' ':<{indent_level * 4}}" + f"// {comment}{end}")

    def add_header(
        self,
        name: str,
        package: str = "",  # noqa: ARG002
        indent_level: int = 0,
    ) -> None:
        """Add the Verilog module header.

        Args:
            name: Module name
            package: Package parameter (unused in Verilog)
            indent_level: The indentation level
        """
        self._add(f"module {name}", indent_level)

    def add_header_end(self, name: str, indent_level: int = 0) -> None:
        """Add the module end statement (no-op for Verilog).

        Args:
            name: Module name (unused)
            indent_level: The indentation level (unused)
        """

    def add_parameter_start(self, indent_level: int = 0) -> None:
        """Start the parameter declaration section.

        Args:
            indent_level: The indentation level
        """
        self._add("#(", indent_level)

    def add_parameter_end(self, indent_level: int = 0) -> None:
        """End the parameter declaration section.

        Args:
            indent_level: The indentation level
        """
        temp = self._content.pop()
        if "//" in temp:
            temp2 = self._content.pop()[:-1]
            self._add(temp2)
            self._add(temp)
        else:
            self._add(temp[:-1])
        self._add(")", indent_level)

    def add_parameter(
        self, name: str, storage_type: str, value: int | str, indent_level: int = 0
    ) -> None:
        """Add a parameter declaration.

        Args:
            name: Parameter name
            storage_type: Parameter type or width specification
            value: Default value, a bare integer or a sized literal
            indent_level: The indentation level
        """
        if storage_type.startswith("["):
            self._add(f"parameter {storage_type} {name}={value},", indent_level)
        else:
            self._add(f"parameter {name}={value},", indent_level)

    def add_port_start(self, indent_level: int = 0) -> None:
        """Start the port declaration section.

        Args:
            indent_level: The indentation level
        """
        self._add("(", indent_level)

    def add_port_end(self, indent_level: int = 0) -> None:
        """End the port declaration section.

        Args:
            indent_level: The indentation level
        """

        def de_comma(x: str) -> str:
            cpos = x.rfind(",")
            if cpos == -1:
                raise ValueError(f"No ',' to remove in {x!r}")
            return x[:cpos] + x[cpos + 1 :]

        temp = self._content.pop()
        if "//" in temp and "," not in temp:
            temp2 = de_comma(self._content.pop())
            self._add(temp2)
            self._add(temp)
        else:
            self._add(de_comma(temp))
        self._add(");", indent_level)

    def add_port_scalar(
        self,
        name: str,
        io: IO,
        reg: bool = False,
        attribute: str = "",
        indent_level: int = 0,
    ) -> None:
        """Add a scalar port declaration.

        Args:
            name: Port name
            io: Input/output direction
            reg: Whether the port should be declared as a `reg` type
            attribute: Additional attributes to add as Verilog attribute
            indent_level: The indentation level
        """
        io_string = io.value.lower()
        if attribute:
            attribute = f"(* FABulous, {attribute} *) "
        reg_string = "reg" if reg else ""
        self._add(f"{attribute}{io_string} {reg_string} {name},", indent_level)

    def add_port_vector(
        self,
        name: str,
        io: IO,
        msb_index: int | str,
        reg: bool = False,
        attribute: str = "",
        indent_level: int = 0,
    ) -> None:
        """Add a vector port declaration.

        Args:
            name: Port name
            io: Input/output direction
            msb_index: Most significant bit index
            reg: Whether port should be declared as `reg` type
            attribute: Additional attributes to add as Verilog attribute
            indent_level: The indentation level
        """
        io_string = io.value.lower()
        reg_string = "reg" if reg else ""
        if attribute:
            attribute = f"(* FABulous, {attribute} *) "
        self._add(
            f"{attribute}{io_string} {reg_string} [{msb_index}:0] {name},", indent_level
        )

    def add_design_description_start(self, name: str, indent_level: int = 0) -> None:
        """Start the design description (no-op for Verilog).

        Args:
            name: Module name (unused)
            indent_level: The indentation level (unused)
        """

    def add_design_description_end(self, indent_level: int = 0) -> None:
        """End the design description with endmodule.

        Args:
            indent_level: The indentation level
        """
        self._add("endmodule", indent_level)

    def add_constant(self, name: str, value: str, indent_level: int = 0) -> None:
        """Add a parameter/constant declaration.

        Args:
            name: Constant name
            value: Constant value
            indent_level: The indentation level
        """
        self._add(f"parameter {name} = {value};", indent_level)

    def add_connection_scalar(
        self, name: str, reg: bool = False, indent_level: int = 0
    ) -> None:
        """Add a scalar `wire` or `reg` declaration.

        Args:
            name: Signal name
            reg: If True, the connection will be declared as a `reg` type.
                 If False, the connection will be declared as a `wire`.
                 Defaults to False.
            indent_level: The indentation level
        """
        con_type = "reg" if reg else "wire"
        self._add(f"{con_type} {name};", indent_level)

    def add_connection_vector(
        self,
        name: str,
        start_index: str | int,
        end_index: str | int = 0,
        reg: bool = False,
        indent_level: int = 0,
    ) -> None:
        """Add a vector wire or reg declaration.

        Args:
            name: Signal name
            start_index: Start index (MSB)
            end_index: End index (LSB)
            reg: Whether to declare as `reg` type
            indent_level: The indentation level
        """
        con_type = "reg" if reg else "wire"
        self._add(f"{con_type}[{start_index}:{end_index}] {name};", indent_level)

    def add_logic_start(self, indent_level: int = 0) -> None:
        """Start the logic section (no-op for Verilog).

        Args:
            indent_level: The indentation level (unused)
        """

    def add_logic_end(self, indent_level: int = 0) -> None:
        """End the logic section (no-op for Verilog).

        Args:
            indent_level: The indentation level (unused)
        """

    def add_instantiation(
        self,
        comp_name: str,
        comp_ins_name: str,
        ports_pairs: list[tuple[str, str]],
        param_pairs: list[tuple[str, str]] | None = None,
        emulate_param_pairs: list[tuple[str, str]] | None = None,
        add_keep: bool = False,
        indent_level: int = 0,
    ) -> None:
        """Add a module instantiation.

        Args:
            comp_name: Module name
            comp_ins_name: Instance name
            ports_pairs: List of (port, signal) pairs for port mapping
            param_pairs: List of (parameter, value) pairs for parameter mapping
            emulate_param_pairs: Parameters for emulation mode only
            add_keep: Whether to add a "keep" attribute to the instance
            indent_level: The indentation level
        """
        if emulate_param_pairs is None:
            emulate_param_pairs = []
        if param_pairs is None:
            param_pairs = []
        if param_pairs:
            port = [f".{i[0]}({i[1]})" for i in param_pairs]
            if add_keep:
                self._add(f"(* keep *) {comp_name}", indent_level=indent_level)
            else:
                self._add(f"{comp_name}", indent_level=indent_level)
            self._add("#(", indent_level=indent_level + 1)
            self._add(
                (f",\n{' ':<{4 * (indent_level + 1)}}").join(port),
                indent_level=indent_level + 1,
            )
            self._add(")", indent_level=indent_level + 1)
            self._add(f"{comp_ins_name}", indent_level=indent_level + 1)
            self._add("(", indent_level=indent_level + 1)
        elif emulate_param_pairs:
            port = [f".{i[0]}({i[1]})" for i in emulate_param_pairs]
            if add_keep:
                self._add(f"(* keep *) {comp_name}", indent_level=indent_level)
            else:
                self._add(f"{comp_name}", indent_level=indent_level)
            self._add("`ifdef EMULATION", indent_level=0)
            self._add("#(", indent_level=indent_level + 1)
            self._add(
                (f",\n{' ':<{4 * (indent_level + 1)}}").join(port),
                indent_level=indent_level + 1,
            )
            self._add(")", indent_level=indent_level + 1)
            self._add("`endif", indent_level=0)
            self._add(f"{comp_ins_name}", indent_level=indent_level + 1)
            self._add("(", indent_level=indent_level + 1)
        else:
            if add_keep:
                self._add(
                    f"(* keep *) {comp_name} {comp_ins_name} (",
                    indent_level=indent_level,
                )
            else:
                self._add(f"{comp_name} {comp_ins_name} (", indent_level=indent_level)

        connect_pair = []
        for i in ports_pairs:
            tmp = i[1].replace("(", "[").replace(")", "]")
            connect_pair.append(f".{i[0]}({tmp})")

        self._add(
            (f",\n{' ':<{4 * (indent_level + 1)}}").join(connect_pair),
            indent_level=indent_level + 1,
        )
        self._add(");", indent_level=indent_level)
        self.add_new_line()

    def add_component_declaration_for_file(self, file_name: Path | str) -> int:
        """Check if a Verilog file uses configuration bits.

        Parameters
        ----------
        file_name : Path | str
            Path to the Verilog file to analyze

        Returns
        -------
        int
            1 if file uses configuration bits, 0 otherwise
        """
        config_port_used = 0  # 1 means is used
        with Path(file_name).open() as f:
            data = f.read()

        if result := re.search(
            r"NumberOfConfigBits.*?(\d+)", data, flags=re.IGNORECASE
        ):
            config_port_used = 1
            if result.group(1) == "0":
                config_port_used = 0

        return config_port_used

    def add_register(
        self,
        reg: str,
        reg_in: str,
        clk: str = "UserCLK",
        inverted: bool = False,
        indent_level: int = 0,
    ) -> None:
        """Add a clocked register always block.

        Args:
            reg: Register output signal name
            reg_in: Register input signal name
            clk: Clock signal name
            inverted: Whether to invert the input
            indent_level: The indentation level
        """
        inv = "~" if inverted else ""
        template = f"""
always @ (posedge {clk})
begin
    {reg} <= {inv}{reg_in};
end
"""
        self._add(template, indent_level)

    def add_assign_scalar(
        self,
        left: str,
        right: str | list[str],
        delay: int = 0,  # noqa: ARG002
        indent_level: int = 0,
        inverted: bool = False,
    ) -> None:
        """Add a continuous assignment statement.

        Args:
            left: Left-hand side signal
            right: Right-hand side signal or expression
            delay: Delay (unused in Verilog implementation)
            inverted: Whether to invert the right-hand side of the expression
            inverted: Whether to invert the right-hand side
        """
        inv = "~" if inverted else ""
        if isinstance(right, list):
            self._add(f"assign {left} = {inv}{{{','.join(right)}}};", indent_level)
        else:
            self._add(f"assign {left} = {inv}{right};")

    def add_assign_vector(
        self,
        left: str,
        right: str,
        width_l: int | str,
        width_r: int | str,
        indent_level: int = 0,
        inverted: bool = False,
    ) -> None:
        """Add a vector slice assignment.

        Args:
            left: Left-hand side signal
            right: Right-hand side signal
            width_l: Upper bound of slice
            width_r: Lower bound of slice
            inverted: Whether to invert the right-hand side of the expression
            inverted: Whether to invert the right-hand side
        """
        inv = "~" if inverted else ""
        self._add(f"assign {left} = {inv}{right}[{width_l}:{width_r}];", indent_level)

    def add_mux_assign(
        self,
        output: str,
        input_vector: str,
        select_vector: str,
        select_low: int,
        select_width: int,
        delay: int = 0,
        indent_level: int = 0,
    ) -> None:
        """Assign a behavioral mux output using a Verilog vector index.

        Args:
            output: Signal driven with the selected input
            input_vector: Concatenated mux inputs being indexed
            select_vector: Vector holding the select bits
            select_low: Index of the lowest select bit
            select_width: Number of select bits
            delay: Assignment delay
            indent_level: The indentation level
        """
        if select_width == 1:
            index = f"{select_vector}[{select_low}]"
        else:
            index = f"{select_vector}[{select_low + select_width - 1}:{select_low}]"
        delay_str = f"#{delay} " if delay else ""
        self._add(
            f"assign {delay_str}{output} = {input_vector}[{index}];", indent_level
        )

    def add_preproc_if_def(self, macro: str, indent_level: int = 0) -> None:
        """Add an `ifdef` preprocessor directive.

        Args:
            macro: Macro name to check
            indent_level: The indentation level
        """
        self._add(f"`ifdef {macro}", indent_level)

    def add_preproc_if_not_def(self, macro: str, indent_level: int = 0) -> None:
        """Add an `ifndef` preprocessor directive.

        Args:
            macro: Macro name to check
            indent_level: The indentation level
        """
        self._add(f"`ifndef {macro}", indent_level)

    def add_preproc_else(self, indent_level: int = 0) -> None:
        """Add an `else` preprocessor directive.

        Args:
            indent_level: The indentation level
        """
        self._add("`else", indent_level)

    def add_preproc_endif(self, indent_level: int = 0) -> None:
        """Add an `endif` preprocessor directive.

        Args:
            indent_level: The indentation level
        """
        self._add("`endif", indent_level)

    def add_bel_map_attribute(
        self, config_bit_values: list[tuple[str, int]], indent_level: int = 0
    ) -> None:
        """Add the BEL mapping attribute as a Verilog attribute.

        Args:
            config_bit_values: List of (name, count) pairs for configuration bits
            indent_level: The indentation level
        """
        template = "(* FABulous, BelMap"
        bit_count = 0
        for value, count in config_bit_values:
            for i in range(count):
                if i == 0:
                    template += f", {value}={bit_count}"
                else:
                    template += f", {value}_{i}={bit_count}"
                bit_count = bit_count + 1

        template += " *)\n"

        self._add(template, indent_level)
