"""The base class for all code generators."""

import abc
from pathlib import Path
from typing import ClassVar

from loguru import logger

from fabulous.fabric_definition.define import IO, HDLType


class CodeGenerator(abc.ABC):
    """The base class for all code generators."""

    hdl_type: ClassVar[HDLType]
    """The HDL this generator emits; flows that differ per language dispatch on it."""

    file_extension: ClassVar[str]
    """Suffix of the files this generator emits, including the dot."""

    @property
    def out_file_name(self) -> Path:
        """Get the output file path.

        Returns
        -------
        Path
            The output file path.
        """
        return self._outFileName

    @property
    def content(self) -> list[str]:
        """Get the content list.

        Returns
        -------
        list[str]
            List of content strings.
        """
        return self._content

    def __init__(self) -> None:
        self._content = []
        self._outFileName = Path()

    def write_to_file(self) -> None:
        """Write the content to the output file.

        Writes all content strings to the specified output file.
        Clears content after writing.
        """
        if self._outFileName == Path():
            logger.critical("OutFileName is not set")
            exit(-1)
        with Path(self._outFileName).open("w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(self._content))
        self._content = []

    @out_file_name.setter
    def out_file_name(self, out_file_name: Path) -> None:
        """Set the output file path.

        Parameters
        ----------
        out_file_name : Path
            The output file path to set.
        """
        self._outFileName = out_file_name

    def _add(self, line: str, indent_level: int = 0) -> None:
        """Add a line to the content with optional indentation.

        Parameters
        ----------
        line : str
            The line of code to add.
        indent_level : int
            The indentation level (each level = 4 spaces). Defaults to 0.
        """
        if indent_level == 0:
            self._content.append(line)
        else:
            self._content.append(f"{' ':<{4 * indent_level}}" + line)

    def pop_last_line(self) -> str:
        """Remove and return the last line from content.

        Returns
        -------
        str
            The last line that was removed.
        """
        return self._content.pop()

    def add_new_line(self) -> None:
        """Add an empty line to the content."""
        self._add("")

    @abc.abstractmethod
    def add_comment(
        self,
        comment: str,
        on_new_line: bool = False,
        end: str = "",
        indent_level: int = 0,
    ) -> None:
        """Add a comment to the code.

        Parameters
        ----------
        comment : str
            The comment text to add.
        on_new_line : bool
            If True, put the comment on a new line. Defaults to False.
        end : str
            The end token of the comment. Defaults to an empty string "".
        indent_level : int
            The level of indentation for the comment. Defaults to 0.

        Examples
        --------
        Verilog
            // **comment**

        VHDL
            -- **comment**
        """

    @abc.abstractmethod
    def add_header(self, name: str, package: str = "", indent_level: int = 0) -> None:
        """Add a header to the code.

        Parameters
        ----------
        name : str
            Name of the module.
        package : str
            The package used by VHDL. Only useful with VHDL.
            Defaults to an empty string ''.
        indent_level : int
            The level of indentation. Defaults to 0.

        Examples
        --------
        ::

            Verilog
                module **name**
            VHDL
                library IEEE;
                use IEEE.std_logic_1164.all;
                use IEEE.NUMERIC_STD.ALL
                **package**
                entity **name** is
        """

    @abc.abstractmethod
    def add_header_end(self, name: str, indent_level: int = 0) -> None:
        """Add end to header. Only useful with VHDL.

        Parameters
        ----------
        name : str
            Name of the module.
        indent_level : int
            The level of indentation. Defaults to 0.

        Examples
        --------
        VHDL
            end entity **name**;
        """

    @abc.abstractmethod
    def add_parameter_start(self, indent_level: int = 0) -> None:
        """Add start of parameters.

        Parameters
        ----------
        indent_level : int
            The level of indentation. Defaults to 0.

        Examples
        --------
        Verilog
            #(

        VHDL
            Generic(
        """

    @abc.abstractmethod
    def add_parameter_end(self, indent_level: int = 0) -> None:
        """Add end of parameters.

        Parameters
        ----------
        indent_level : int
            The level of indentation. Defaults to 0.

        Examples
        --------
        Verilog
            )

        VHDL
            );
        """

    @abc.abstractmethod
    def add_parameter(
        self, name: str, storage_type: str, value: int | str, indent_level: int = 0
    ) -> None:
        """Add a parameter.

        Parameters
        ----------
        name : str
            Name of the parameter.
        storage_type : str
            Type of the parameter. Only useful with VHDL.
        value : int | str
            Value of the parameter; a bare integer, or a sized literal such as
            `"8'b0"` for a vector parameter.
        indent_level : int
            The level of indentation. Defaults to 0.

        Examples
        --------
        Verilog
            parameter **name** = **value**

        VHDL
            **name** : **type** := **value**;
        """

    @abc.abstractmethod
    def add_port_start(self, indent_level: int = 0) -> None:
        """Add start of ports.

        Parameters
        ----------
        indent_level : int
            The level of indentation. Defaults to 0.

        Examples
        --------
        Verilog
            (

        VHDL
            port (
        """

    @abc.abstractmethod
    def add_port_end(self, indent_level: int = 0) -> None:
        """Add end of ports.

        Parameters
        ----------
        indent_level : int
            The level of indentation. Defaults to 0.

        Examples
        --------
        Verilog
            );

        VHDL
            );
        """

    @abc.abstractmethod
    def add_port_scalar(
        self,
        name: str,
        io: IO,
        reg: bool = False,
        attribute: str = "",
        indent_level: int = 0,
    ) -> None:
        """Add a scalar port.

        Parameters
        ----------
        name : str
            Name of the port.
        io : IO
            Direction of the port (input, output, inout).
        reg: bool
            port is a register. Only useful with Verilog.
        attribute: str
            Add a FABulous ATTRIBUTE to the port.
        indent_level : int
            The level of indentation. Defaults to 0.

        Examples
        --------
        Verilog
            **(* FABulous, ATTRIBUTE *)** **io** **reg** **name**

        VHDL
            **name** : **io** STD_LOGIC; **-- ATTRIBUTE**
        """

    @abc.abstractmethod
    def add_port_vector(
        self,
        name: str,
        io: IO,
        msb_index: str | int,
        reg: bool = False,
        attribute: str = "",
        indent_level: int = 0,
    ) -> None:
        """Add a vector port.

        Parameters
        ----------
        name : str
            Name of the port.
        io : IO
            Direction of the port (input, output, inout).
        msb_index : str | int
            Index of the MSB of the vector. Can be a string.
        reg : bool
            port is a register. Only useful with Verilog.
        attribute : str
            Add a FABulous ATTRIBUTE to the port.
        indent_level : int
            The level of indentation. Defaults to 0.

        Examples
        --------
        Verilog
            **(* FABulous, ATTRIBUTE *)** **io** **reg** [**msb_index**:0] **name**

        VHDL
            **name** : **io** STD_LOGIC_VECTOR(**msb_index** downto 0); **-- ATTRIBUTE**
        """

    @abc.abstractmethod
    def add_design_description_start(self, name: str, indent_level: int = 0) -> None:
        """Add start of design description. Only useful with VHDL.

        Parameters
        ----------
        name : str
            Name of the module.
        indent_level : int
            The level of indentation. Defaults to 0.

        Examples
        --------
        VHDL
            architecture Behavioral of **name** is
        """

    @abc.abstractmethod
    def add_design_description_end(self, indent_level: int = 0) -> None:
        """Add end of design description.

        Parameters
        ----------
        indent_level : int
            The level of indentation. Defaults to 0.

        Examples
        --------
        Verilog
            endmodule

        VHDL
            end architecture Behavioral
        """

    @abc.abstractmethod
    def add_constant(self, name: str, value: str, indent_level: int = 0) -> None:
        """Add a constant.

        Parameters
        ----------
        name : str
            Name of the constant.
        value : str
            The value of the constant.
        indent_level : int
            The level of indentation. Defaults to 0.

        Examples
        --------
            Verilog
                parameter **name** = **value**;

            VHDL
                constant **name** : STD_LOGIC := **value**;
        """

    @abc.abstractmethod
    def add_connection_scalar(
        self, name: str, reg: bool = False, indent_level: int = 0
    ) -> None:
        """Add a scalar connection.

        Parameters
        ----------
        name : str
            Name of the connection
        reg : bool
            Connection is a register. Only useful with Verilog.
        indent_level : int
            The indentation Level. Defaults to 0.

        Examples
        --------
        Verilog:
            wire/reg **name**;
        VHDL:
            signal **name** : STD_LOGIC;
        """

    @abc.abstractmethod
    def add_connection_vector(
        self,
        name: str,
        start_index: str | int,
        end_index: str | int = 0,
        reg: bool = False,
        indent_level: int = 0,
    ) -> None:
        """Add a vector connection.

        Parameters
        ----------
        name : str
            Name of the connection
        start_index : str | int
            Start index of the vector.
        end_index : str | int
            End index of the vector. Defaults to 0.
        reg : bool
            Connection is a register. Only useful with Verilog.
        indent_level : int
            The indentation Level. Defaults to 0.

        Examples
        --------
        Verilog:
            wire/reg [**start_index**:**end**] **name**;
        VHDL:
            signal **name** : STD_LOGIC_VECTOR( **start_index** downto **end_index** );
        """

    @abc.abstractmethod
    def add_logic_start(self, indent_level: int = 0) -> None:
        """Add start of logic. Only useful with VHDL.

        Parameters
        ----------
        indent_level : int
            The indentation Level. Defaults to 0.

        Examples
        --------
        Verilog:
            No equivalent construct.
        VHDL:
            begin
        """

    @abc.abstractmethod
    def add_logic_end(self, indent_level: int = 0) -> None:
        """Add end of logic. Only useful with VHDL.

        Examples
        --------
        VHDL:
            end

        Parameters
        ----------
        indent_level : int
            The indentation Level. Defaults to 0.
        """

    @abc.abstractmethod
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
        """Add an instantiation.

        Align ports and signals such that `ports[i]` corresponds to `signals[i]`
        for all indices i.

        This is also the same case for `paramPorts` and `paramSignals`.

        Parameters
        ----------
        comp_name : str
            Name of the component.
        comp_ins_name : str
            Name of the component instance.
        ports_pairs : list[tuple[str, str]]
            List of tuples pairing component ports with signals.
        param_pairs : list[tuple[str, str]] | None
            List of tuples pairing parameter ports with parameter signals.
            Defaults to None.
        emulate_param_pairs : list[tuple[str, str]] | None
            List of parameter signals of the component in emulation mode only.
            Defaults to None.
        add_keep : bool
            Whether to add a FABulous "keep" attribute to the instance.
            Defaults to False.
        indent_level : int
            The level of indentation. Defaults to 0.

        Examples
        --------
        Verilog:
            **comp_name** **comp_ins_name** # (
                . **param_pairs[0]** (**paramSignals[0]**),
                . **param_pairs[1]** (**paramSignals[1]**),
                ...
                . **param_pairs[n]** (**paramSignals[n]**)
                ) (
                . **compPorts[0]** (**signals[0]**),
                . **compPorts[1]** (**signals[1]**),
                ...
                . **compPorts[n]** (**signals[n]**)
            );

        VHDL:
            **comp_ins_name** : **comp_name**
                generic map (
                    **param_pairs[0]** => **paramSignals[0]**,
                    **param_pairs[1]** => **paramSignals[1]**,
                    ...
                    **param_pairs[i]** => **paramSignals[i]**
                )
                port map (
                    **compPorts[i]** => **signals[i]**,
                    **compPorts[i]** => **signals[i]**,
                    **compPorts[i]** => **signals[i]**
                );
        """

    @abc.abstractmethod
    def add_component_declaration_for_file(self, file_name: str) -> int:
        """Add a component declaration for a file.

        Only usefull for VHDL. It copies the entity declaration
        from the specified VHDL file and replaces the entity with the component to
        ensure compatibility in VHDL code.

        Parameters
        ----------
        file_name : str
            Name of the VHDL file.

        Returns
        -------
        int
            1 if the component/file uses configuration bits, 0 otherwise.
        """

    @abc.abstractmethod
    def add_register(
        self,
        reg: str,
        reg_in: str,
        clk: str = "CLK",
        inverted: bool = False,
        indent_level: int = 0,
    ) -> None:
        r"""Add a register.

        Parameters
        ----------
        reg : str
            The name of the register.
        reg_in : str
            The input signal of the register.
        clk : str
            The clock signal of the register. Defaults to "UserCLK".
        inverted : bool
            Invert the input signal. Defaults to False.
        indent_level : int
            The level of indentation. Defaults to 0.

        Examples
        --------
        Verilog:
        ::

            always @ (posedge **clk**)
            begin
                **reg** <= **inv** **reg_in**;
            end

        VHDL:
        ::

            process(**clk**)
            begin
                if **clk**'event and **clk**='1' then
                        **reg** <= **inv** **reg_in**;
                end if;
            end process;
        """

    @abc.abstractmethod
    def add_assign_scalar(
        self,
        left: str,
        right: str | list[str],
        delay: int = 0,
        indent_level: int = 0,
        inverted: bool = False,
    ) -> None:
        """Add a scalar assign statement.

        Delay is provided by currently not being used by any of the code generator.

        Parameters
        ----------
        left : str
            The left hand side of the assign statement.
        right : str | list[str]
            The right hand side of the assign statement; a list is
            concatenated in the target language.
        delay : int
            Delay in the assignment. Defaults to 0.
        indent_level : int
            The indentation Level. Defaults to 0.
        inverted : bool
            Invert **right**. Default False.

        Examples
        --------
        Verilog:
            assign **left** = **right**;

        VHDL:
            **left** <= **right** after **delay** ps;
        """

    @abc.abstractmethod
    def add_assign_vector(
        self,
        left: str,
        right: str,
        width_l: str | int,
        width_r: str | int,
        indent_level: int = 0,
        inverted: bool = False,
    ) -> None:
        """Add a vector assign statement.

        Parameters
        ----------
        left : str
            The left hand side of the assign statement.
        right : str
            The right hand side of the assign statement.
        width_l : str | int
            The start index of the vector.
        width_r : str | int
            The end index of the vector.
        indent_level : int
            The indentation Level. Defaults to 0.
        inverted : bool
            Invert **right**. Default False.

        Examples
        --------
        Verilog:
            assign **left** = **right** [**width_l**:**width_r**];

        VHDL:
            **left** <= **right** ( **width_l** downto *width_r* );
        """

    @abc.abstractmethod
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
        """Assign a behavioral multiplexer output from a select slice.

        Drives **output** with the element of **input_vector** chosen by the
        ``select_width``-bit slice of **select_vector** starting at bit
        **select_low**. Each backend emits the indexing in its own syntax: a
        Verilog vector index, a VHDL ``to_integer(unsigned(...))`` conversion.

        Parameters
        ----------
        output : str
            The signal driven with the selected input.
        input_vector : str
            The concatenated mux inputs being indexed.
        select_vector : str
            The vector holding the select bits (e.g. ``ConfigBits``).
        select_low : int
            Index of the lowest select bit within **select_vector**.
        select_width : int
            Number of select bits.
        delay : int
            Delay in the assignment. Defaults to 0.
        indent_level : int
            The indentation Level. Defaults to 0.

        Examples
        --------
        Verilog:
            assign **output** = **input_vector**[**select_vector**[high:low]];

        VHDL:
            **output** <= **input_vector**(to_integer(unsigned(
            **select_vector**(high downto low)))) after **delay** ps;
        """

    @abc.abstractmethod
    def add_preproc_if_def(self, macro: str, indent_level: int = 0) -> None:
        r"""Add a preprocessor "ifdef".

        Parameters
        ----------
        macro : str
            The macro to check for.
        indent_level : int
            The indentation Level. Defaults to 0.

        Examples
        --------
        Verilog:
            \`ifdef **macro**

        VHDL:
            unsupported
        """

    @abc.abstractmethod
    def add_preproc_if_not_def(self, macro: str, indent_level: int = 0) -> None:
        r"""Add a preprocessor "ifndef".

        Parameters
        ----------
        macro : str
            The macro to check for.
        indent_level : int
            The indentation Level. Defaults to 0.

        Examples
        --------
        Verilog:
            \`ifndef **macro**

        VHDL:
            unsupported
        """

    @abc.abstractmethod
    def add_preproc_else(self, indent_level: int = 0) -> None:
        r"""Add a preprocessor "else".

        Parameters
        ----------
        indent_level : int
            The indentation Level. Defaults to 0.

        Examples
        --------
        Verilog:
            \`else

        VHDL:
            unsupported
        """

    @abc.abstractmethod
    def add_preproc_endif(self, indent_level: int = 0) -> None:
        r"""Add a preprocessor "endif".

        Parameters
        ----------
        indent_level : int
            The indentation Level. Defaults to 0.

        Examples
        --------
        Verilog:
            \`endif

        VHDL:
            unsupported
        """

    @abc.abstractmethod
    def add_bel_map_attribute(
        self, config_bit_values: list[tuple[str, int]], indent_level: int = 0
    ) -> None:
        r"""Add a BelMap.

        Parameters
        ----------
        config_bit_values : list[tuple[str, int]]
            The list of config bit value information.
            Each config bit should have a name and number of bits
            Should be sorted by number list is equal to NoConfigBits map.

        indent_level : int
            The indentation Level. Defaults to 0.

        Examples
        --------
            input:
                list[("INIT", 3), ("FF", 1)]

            Verilog:
            ```
                (*FABulous, BelMap, INIT=0, INIT_1=1, INIT_2=2,FF=3 *)
            ```
            VHDL:
            ```
                -- (* FABulous, BelMap, INIT=0, INIT[1]=1, INIT[2]=2, FF=3 *)
            ```
        """
