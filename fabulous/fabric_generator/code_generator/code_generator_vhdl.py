"""The VHDL code generator."""

import re
from pathlib import Path
from typing import Never

from fabulous.fabric_definition.define import IO, HDLType
from fabulous.fabric_generator.code_generator.code_generator import CodeGenerator


class VHDLCodeGenerator(CodeGenerator):
    """The VHDL writer class.

    This is the template for generating VHDL code.
    """

    hdl_type = HDLType.VHDL
    file_extension = ".vhdl"

    def add_comment(
        self,
        comment: str,
        on_new_line: bool = False,
        end: str = "",
        indent_level: int = 0,
    ) -> None:
        """Add a VHDL comment to the generated code.

        Parameters
        ----------
        comment : str
            The comment text to add
        on_new_line : bool
            Whether to add the comment on a new line
        end : str
            Additional text to append at the end
        indent_level : int
            The indentation level for the comment
        """
        if on_new_line:
            self._add("")
        if self._content:
            self._content[-1] += f"{' ':<{indent_level * 4}}" + f"-- {comment}{end}"
        else:
            self._add(f"{' ':<{indent_level * 4}}" + f"-- {comment}{end}")

    def add_header(self, name: str, package: str = "", indent_level: int = 0) -> None:
        """Add VHDL entity header with standard libraries.

        Parameters
        ----------
        name : str
            Entity name
        package : str
            Additional package to include
        indent_level : int
            The indentation level
        """
        #   library template
        self._add(f"package attr_pack_{name} is")
        self._add(" attribute keep : string;")
        self._add("end package;")
        self._add("library IEEE;", indent_level)
        self._add("use IEEE.STD_LOGIC_1164.ALL;", indent_level)
        self._add("use IEEE.NUMERIC_STD.ALL;", indent_level)
        self._add("use work.my_package.all;", indent_level)
        if package != "":
            self._add(package, indent_level)
        self._add(f"entity {name} is", indent_level)

    def add_header_end(self, name: str, indent_level: int = 0) -> None:
        """Add the entity end statement.

        Parameters
        ----------
        name : str
            Entity name
        indent_level : int
            The indentation level
        """
        self._add(f"end entity {name};", indent_level)

    def add_parameter_start(self, indent_level: int = 0) -> None:
        """Start the generic parameter declaration section.

        Parameters
        ----------
        indent_level : int
            The indentation level
        """
        self._add("Generic(", indent_level)

    def add_parameter_end(self, indent_level: int = 0) -> None:
        """End the generic parameter declaration section.

        Parameters
        ----------
        indent_level : int
            The indentation level
        """
        temp = self._content.pop()
        if "--" in temp:
            temp2 = self._content.pop()[:-1]
            self._add(temp2)
            self._add(temp)
        else:
            self._add(temp[:-1])
        self._add(");", indent_level)

    def add_parameter(
        self, name: str, storage_type: str, value: int | str, indent_level: int = 0
    ) -> None:
        """Add a generic parameter declaration.

        Parameters
        ----------
        name : str
            Parameter name
        storage_type : str
            Parameter type
        value : int | str
            Default value
        indent_level : int
            The indentation level
        """
        self._add(f"{name} : {storage_type} := {value};", indent_level)

    def add_port_start(self, indent_level: int = 0) -> None:
        """Start the port declaration section.

        Parameters
        ----------
        indent_level : int
            The indentation level
        """
        self._add("Port (", indent_level)

    def add_port_end(self, indent_level: int = 0) -> None:
        """End the port declaration section.

        Parameters
        ----------
        indent_level : int
            The indentation level
        """

        def de_semicolon(x: str) -> str:
            cpos = x.rfind(";")
            if cpos == -1:
                raise ValueError(f"No ';' to remove in {x!r}")
            return x[:cpos] + x[cpos + 1 :]

        temp = self._content.pop()
        if "--" in temp and ";" not in temp:
            temp2 = de_semicolon(self._content.pop())
            self._add(temp2)
            self._add(temp)
        else:
            self._add(de_semicolon(temp))
        self._add(");", indent_level)

    def add_port_scalar(
        self,
        name: str,
        io: IO,
        reg: bool = False,  # noqa: ARG002
        attribute: str = "",
        indent_level: int = 0,
    ) -> None:
        """Add a scalar port declaration.

        Parameters
        ----------
        name : str
            Port name
        io : IO
            Input/output direction
        reg : bool
            Register flag (unused in VHDL)
        attribute : str
            Additional attributes to add as a comment
        indent_level : int
            The indentation level
        """
        io_vhdl = ""
        if io.value.lower() == "input":
            io_vhdl = "in"
        elif io.value.lower() == "output":
            io_vhdl = "out"
        if attribute:
            attribute = f" -- {attribute}"
        self._add(
            f"{name:<10} : {io_vhdl} STD_LOGIC;{attribute}", indent_level=indent_level
        )

    def add_port_vector(
        self,
        name: str,
        io: IO,
        msb_index: str | int,
        reg: bool = False,  # noqa: ARG002
        attribute: str = "",
        indent_level: int = 0,
    ) -> None:
        """Add a vector port declaration.

        Parameters
        ----------
        name : str
            Port name
        io : IO
            Input/output direction
        msb_index : str | int
            Most significant bit index
        reg : bool
            Register flag (unused in VHDL)
        attribute : str
            Additional attributes to add as a comment
        indent_level : int
            The indentation level
        """
        io_vhdl = ""
        if io.value.lower() == "input":
            io_vhdl = "in"
        elif io.value.lower() == "output":
            io_vhdl = "out"
        if attribute:
            attribute = f" -- {attribute}"
        self._add(
            f"{name:<10} : {io_vhdl} STD_LOGIC_VECTOR( {msb_index} downto 0 );"
            f"{attribute}",
            indent_level=indent_level,
        )

    def add_design_description_start(self, name: str, indent_level: int = 0) -> None:
        """Start the architecture declaration.

        Parameters
        ----------
        name : str
            Entity name
        indent_level : int
            The indentation level
        """
        self._add(f"architecture Behavioral of {name} is", indent_level)

    def add_design_description_end(self, indent_level: int = 0) -> None:
        """End the architecture declaration.

        Parameters
        ----------
        indent_level : int
            The indentation level
        """
        self._add("end architecture Behavioral;", indent_level)

    def add_constant(self, name: str, value: str, indent_level: int = 0) -> None:
        """Add a constant declaration.

        Parameters
        ----------
        name : str
            Constant name
        value : str
            Constant value
        indent_level : int
            The indentation level
        """
        self._add(f"constant {name} : STD_LOGIC := '{value}';", indent_level)

    def add_connection_scalar(
        self,
        name: str,
        reg: bool = False,  # noqa: ARG002
        indent_level: int = 0,
    ) -> None:
        """Add a scalar signal declaration.

        Parameters
        ----------
        name : str
            Signal name
        reg : bool
            Register flag (unused in VHDL)
        indent_level : int
            The indentation level
        """
        self._add(f"signal {name} : STD_LOGIC;", indent_level)

    def add_connection_vector(
        self,
        name: str,
        start_index: str | int,
        end_index: str | int = 0,
        reg: bool = False,  # noqa: ARG002
        indent_level: int = 0,
    ) -> None:
        """Add a vector signal declaration.

        Parameters
        ----------
        name : str
            Signal name
        start_index : str | int
            Start index (MSB)
        end_index : str | int
            End index (LSB)
        reg : bool
            Register flag (unused in VHDL)
        indent_level : int
            The indentation level
        """
        self._add(
            f"signal {name} : STD_LOGIC_VECTOR( {start_index} downto {end_index} );",
            indent_level,
        )

    def add_logic_start(self, indent_level: int = 0) -> None:
        """Start the logic section (begin statement).

        Parameters
        ----------
        indent_level : int
            The indentation level
        """
        self._add("\nbegin\n", indent_level)

    def add_logic_end(self, indent_level: int = 0) -> None:
        """End the logic section (end statement).

        Parameters
        ----------
        indent_level : int
            The indentation level
        """
        self._add("\nend\n", indent_level)

    def add_register(
        self,
        reg: str,
        reg_in: str,
        clk: str = "UserCLK",
        inverted: bool = False,
        indent_level: int = 0,
    ) -> None:
        """Add a clocked register process.

        Parameters
        ----------
        reg : str
            Register output signal name
        reg_in : str
            Register input signal name
        clk : str
            Clock signal name
        inverted : bool
            Whether to invert the input
        indent_level : int
            The indentation level
        """
        inv = "not " if inverted else ""
        template = f"""
process({clk})
begin
    if {clk}'event and {clk}='1' then
        {reg} <= {inv}{reg_in};
    end if;
end process;
"""
        self._add(template, indent_level)

    def add_assign_scalar(
        self,
        left: str,
        right: str | list[str],
        delay: int = 0,
        indent_level: int = 0,
        inverted: bool = False,
    ) -> None:
        """Add a signal assignment statement.

        Parameters
        ----------
        left : str
            Left-hand side signal
        right : str | list[str]
            Right-hand side signal or expression
        delay : int
            Delay in picoseconds
        indent_level : int
            The indentation level
        inverted : bool
            Whether to invert the right-hand side
        """
        inv = "not " if inverted else ""
        if isinstance(right, list):
            self._add(
                f"{left} <= {inv}{' & '.join(right)} after {delay} ps;", indent_level
            )
        else:
            left = (
                str(left).replace(":", " downto ").replace("[", "(").replace("]", ")")
            )
            right = (
                str(right).replace(":", " downto ").replace("[", "(").replace("]", ")")
            )
            self._add(f"{left} <= {inv}{right} after {delay} ps;", indent_level)

    def add_assign_vector(
        self,
        left: str,
        right: str,
        width_l: str | int,
        width_r: str | int,
        indent_level: int = 0,
        inverted: bool = False,
    ) -> None:
        """Add a vector slice assignment.

        Parameters
        ----------
        left : str
            Left-hand side signal
        right : str
            Right-hand side signal
        width_l : str | int
            Upper bound of slice
        width_r : str | int
            Lower bound of slice
        indent_level : int
            The indentation level
        inverted : bool
            Whether to invert the right-hand side
        """
        inv = "not " if inverted else ""
        self._add(
            f"{left} <= {inv}{right}( {width_l} downto {width_r} );", indent_level
        )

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
        """Assign a behavioral mux output, converting the select slice to integer.

        VHDL array indices must be integers, so the ``std_logic_vector`` select
        slice is converted with ``to_integer(unsigned(...))``.

        Parameters
        ----------
        output : str
            Signal driven with the selected input.
        input_vector : str
            Concatenated mux inputs being indexed.
        select_vector : str
            Vector holding the select bits.
        select_low : int
            Index of the lowest select bit.
        select_width : int
            Number of select bits.
        delay : int
            Delay in picoseconds.
        indent_level : int
            The indentation level.
        """
        select_high = select_low + select_width - 1
        index = (
            f"to_integer(unsigned({select_vector}({select_high} downto {select_low})))"
        )
        delay_str = f" after {delay} ps" if delay else ""
        self._add(f"{output} <= {input_vector}({index}){delay_str};", indent_level)

    def add_instantiation(
        self,
        comp_name: str,
        comp_ins_name: str,
        ports_pairs: list[tuple[str, str]],
        param_pairs: list[tuple[str, str]] | None = None,
        emulate_param_pairs: list[tuple[str, str]] | None = None,
        add_keep: bool = False,  # noqa: ARG002 — accepted for API parity; VHDL has no keep attr
        indent_level: int = 0,
    ) -> None:
        """Add a component instantiation.

        Parameters
        ----------
        comp_name : str
            Component name
        comp_ins_name : str
            Instance name
        ports_pairs : list[tuple[str, str]]
            List of (port, signal) pairs for port mapping
        param_pairs : list[tuple[str, str]] | None
            List of (parameter, value) pairs for generic mapping
        emulate_param_pairs : list[tuple[str, str]] | None
            Additional parameters (unused)
        add_keep : bool
            Accepted for API parity with the Verilog generator (no-op in VHDL)
        indent_level : int
            The indentation level
        """
        if emulate_param_pairs is None:
            emulate_param_pairs = []
        if param_pairs is None:
            param_pairs = []
        self._add(f"{comp_ins_name} : {comp_name}", indent_level=indent_level)
        if param_pairs:
            connect_pair = []
            self._add("generic map (", indent_level=indent_level + 1)
            for i in param_pairs:
                connect_pair.append(f"{i[0]} => {i[1]}")
            self._add(
                (f",\n{' ':<{4 * (indent_level + 2)}}").join(connect_pair),
                indent_level=indent_level + 2,
            )
            self._add(")", indent_level=indent_level + 1)

        self._add("Port map(", indent_level=indent_level + 1)
        connect_pair = []
        for p, s in ports_pairs:
            # NOTE: This is a temporary fix for the issue of curly braces in the port
            # names and needs to be fixed properly a later refactoring of the code
            # generation
            port = p.replace("{", "(").replace("}", ")")
            signal = s.replace("{", "(").replace("}", ")")
            if "[" in port:
                port = port.replace("[", "(").replace("]", ")").replace(":", " downto ")
            if "[" in signal:
                signal = (
                    signal.replace("[", "(").replace("]", ")").replace(":", " downto ")
                )
            split = signal.split(",")
            if len(split) == 1:
                rhs = signal or "open"
                connect_pair.append(f"{port} => {rhs}")
            else:
                for idx, sn in zip(reversed(range(len(split))), split, strict=True):
                    connect_pair.append(
                        f"{port}({idx}) => {sn.replace('(', '').replace(')', '')}"
                    )

        self._add(
            (f",\n{' ':<{4 * (indent_level + 2)}}").join(connect_pair),
            indent_level=indent_level + 2,
        )
        self._add(");", indent_level=indent_level + 1)
        self.add_new_line()

    def add_component_declaration_for_file(self, file_name: str | Path) -> int:
        """Add a component declaration extracted from a VHDL file.

        Parameters
        ----------
        file_name : str | Path
            Path to the VHDL file to extract the component from.

        Returns
        -------
        int
            1 if the component uses configuration bits; 0 otherwise.

        Raises
        ------
        ValueError
            If the file contains no entity declaration.
        """
        config_port_used = 0
        with Path(file_name).open() as f:
            data = f.read()

        if result := re.search(
            r"NumberOfConfigBits.*?(\d+)", data, flags=re.IGNORECASE
        ):
            config_port_used = 1
            if result.group(1) == "0":
                config_port_used = 0

        entity = re.search(
            r"^entity.*?end entity.*?;", data, flags=re.MULTILINE | re.DOTALL
        )
        if entity is None:
            raise ValueError("No entity declaration found in the VHDL source.")
        component = entity.group(0).replace("entity", "component")
        result_list = []
        for i in component.splitlines():
            if "attribute" not in i:
                result_list.append(i)

        self._add("\n".join(result_list))
        self.add_new_line()
        return config_port_used

    def add_preproc_if_def(
        self,
        macro: str,  # noqa: ARG002
        indent_level: int = 0,  # noqa: ARG002
    ) -> Never:
        """Define to keep parity with Verilog.

        VHDL does not support preprocessor directives.

        Parameters
        ----------
        macro : str
            Macro name (unused).
        indent_level : int
            Indentation level (unused).

        Returns
        -------
        Never
            This function always raises an exception.

        Raises
        ------
        AssertionError
            Always, as VHDL doesn't support preprocessing.
        """
        raise AssertionError("preprocessor not supported in VHDL")

    def add_preproc_if_not_def(
        self,
        macro: str,  # noqa: ARG002
        indent_level: int = 0,  # noqa: ARG002
    ) -> Never:
        """Define to keep parity with Verilog.

        VHDL does not support preprocessor directives.

        Parameters
        ----------
        macro : str
            Macro name (unused).
        indent_level : int
            Indentation level (unused).

        Returns
        -------
        Never
            This function always raises an exception.

        Raises
        ------
        AssertionError
            Always, as VHDL doesn't support preprocessing.
        """
        raise AssertionError("preprocessor not supported in VHDL")

    def add_preproc_else(self, indent_level: int = 0) -> Never:  # noqa: ARG002
        """Define to keep parity with Verilog.

        VHDL does not support preprocessor directives.

        Parameters
        ----------
        indent_level : int
            Indentation level (unused).

        Returns
        -------
        Never
            This function always raises an exception.

        Raises
        ------
        AssertionError
            Always, as VHDL doesn't support preprocessing.
        """
        raise AssertionError("preprocessor not supported in VHDL")

    def add_preproc_endif(self, indent_level: int = 0) -> Never:  # noqa: ARG002
        """Define to keep parity with Verilog.

        VHDL does not support preprocessor directives.

        Parameters
        ----------
        indent_level : int
            Indentation level (unused).

        Returns
        -------
        Never
            This function always raises an exception.

        Raises
        ------
        AssertionError
            Always, as VHDL doesn't support preprocessing.
        """
        raise AssertionError("preprocessor not supported in VHDL")

    def add_bel_map_attribute(
        self, config_bit_values: list[tuple[str, int]], indent_level: int = 0
    ) -> None:
        """Add the BEL mapping attribute as a VHDL comment.

        Parameters
        ----------
        config_bit_values : list[tuple[str, int]]
            List of (name, count) pairs for configuration bits
        indent_level : int
            The indentation level
        """
        template = "-- (* FABulous, BelMap"
        bit_count = 0
        for key, count in config_bit_values:
            for i in range(count):
                if i == 0:
                    template += f", {key}={bit_count}"
                else:
                    template += f", {key}[{i}]={bit_count}"
                bit_count = bit_count + 1

        template += " *)\n"

        self._add(template, indent_level)
