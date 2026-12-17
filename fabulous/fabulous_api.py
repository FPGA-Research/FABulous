"""FABulous API module for fabric and geometry generation.

This module provides the main API class for managing FPGA fabric generation, including
parsing fabric definitions, generating HDL code, creating geometries, and handling
various fabric-related operations.
"""

import shutil
from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING, Literal, cast, overload  # noqa: TID251

from loguru import logger

from fabulous.fabric_cad.gen_bitstream_spec import generate_bitstream_spec
from fabulous.fabric_cad.gen_design_top_wrapper import generate_user_design_top_wrapper
from fabulous.fabric_cad.timing_model.fabulous_timing_model_interface import (
    FABulousTimingModelInterface,
)
from fabulous.fabric_cad.timing_model.models import (
    TimingModelConfig,
    TimingModelMode,
    TimingModelStaTools,
    TimingModelSynthTools,
    TimingModelTarget,
)

# Importing Modules from FABulous Framework.
from fabulous.fabric_definition.bel import Bel
from fabulous.fabric_definition.define import ConfigBitMode, HDLType, Side
from fabulous.fabric_definition.fabric import Fabric
from fabulous.fabric_definition.supertile import SuperTile
from fabulous.fabric_definition.switch_matrix import SwitchMatrix
from fabulous.fabric_definition.tile import Tile
from fabulous.fabric_generator.code_generator import CodeGenerator
from fabulous.fabric_generator.gds_generator.flows.fabric_macro_flow import (
    FABulousFabricMacroFlow,
    FABulousFabricVHDLMacroFlow,
)
from fabulous.fabric_generator.gds_generator.flows.fabric_optimisation_flow import (
    FABulousFabricOptimisationFlow,
)
from fabulous.fabric_generator.gds_generator.flows.tile_macro_flow import (
    FABulousTileMacroFlow,
    FABulousTileVerilogMacroFlow,
    FABulousTileVHDLMacroFlow,
)
from fabulous.fabric_generator.gds_generator.gen_io_pin_config_yaml import (
    generate_io_pin_order_config,
)
from fabulous.fabric_generator.gds_generator.helper import start_flow
from fabulous.fabric_generator.gds_generator.steps.tile_area_opt import OptMode
from fabulous.fabric_generator.gen_fabric.fabric_automation import gen_io_bel
from fabulous.fabric_generator.gen_fabric.gen_configmem import (
    generate_super_tile_config_mem,
)
from fabulous.fabric_generator.gen_fabric.gen_fabric import generate_fabric
from fabulous.fabric_generator.gen_fabric.gen_switchmatrix import (
    gen_super_tile_switch_matrix,
    gen_tile_switch_matrix,
)
from fabulous.fabric_generator.gen_fabric.gen_tile import (
    generate_super_tile,
    generate_tile,
)
from fabulous.fabric_generator.gen_fabric.gen_top_wrapper import generate_top_wrapper
from fabulous.fabulous_settings import get_context
from fabulous.geometry_generator.geometry_gen import GeometryGenerator

if TYPE_CHECKING:
    from fabulous.plugins.manager import PluginManager


def _resolve_pdk(pdk: str | None, pdk_root: Path | None) -> tuple[str, Path]:
    """Return the given PDK, or the project PDK installed and ready.

    Parameters
    ----------
    pdk : str | None
        PDK name, or None for the project PDK.
    pdk_root : Path | None
        PDK root, or None for the project PDK.

    Returns
    -------
    tuple[str, Path]
        The PDK name and root to use.

    Raises
    ------
    ValueError
        If only one of `pdk` and `pdk_root` is given.
    """
    if pdk is None and pdk_root is None:
        get_context().check_pdk()
        return cast("str", get_context().pdk), cast("Path", get_context().pdk_root)
    if pdk is None or pdk_root is None:
        raise ValueError(
            f"Pass both pdk and pdk_root, or neither to use the project PDK; "
            f"got pdk={pdk!r}, pdk_root={pdk_root!r}."
        )
    return pdk, pdk_root


class FABulousAPI:
    """Class for managing fabric and geometry generation.

    This class parses fabric data from 'fabric.csv', generates fabric layouts,
    geometries, models for nextpnr, as well as
    other fabric-related functions.

    If 'fabric_csv' is provided, parses fabric data and initialises
    'fabricGenerator' and 'geometry_generator' with parsed data.

    If using VHDL, changes the extension from '.v' to'.vhdl'.

    Parameters
    ----------
    writer : CodeGenerator
        Object responsible for generating code from code_generator.py
    plugin_manager : PluginManager
        The plugin manager resolving parsers and firing lifecycle hooks.
    fabric_csv : str | Path | None
        Path to a fabric file to load, by default None. Its suffix selects the
        parser.

    Attributes
    ----------
    geometry_generator : GeometryGenerator
        Object responsible for generating geometry-related outputs.
    fabric : Fabric
        Represents the parsed fabric data.
    """

    geometry_generator: GeometryGenerator
    fabric: Fabric

    def __init__(
        self,
        writer: CodeGenerator,
        plugin_manager: "PluginManager",
        fabric_csv: str | Path | None = None,
    ) -> None:
        self.writer = writer
        self.plugin_manager = plugin_manager
        if fabric_csv is not None:
            self.load_fabric(Path(fabric_csv))

    def set_writer_output_file(self, output_dir: Path) -> None:
        """Set the output file directory for the write object.

        Parameters
        ----------
        output_dir : Path
            Directory path where output files will be saved.
        """
        logger.info(f"Output file: {output_dir}")
        self.writer.out_file_name = output_dir

    def load_fabric(self, fabric_dir: Path) -> None:
        """Load fabric data from a file.

        The file suffix selects a parser provider from the plugin manager, which
        raises `PluginError` when no parser claims that suffix. After the fabric
        is built, the `fabulous_after_fabric_loaded` hook fires.

        Parameters
        ----------
        fabric_dir : Path
            Path to the fabric file.
        """
        parse = self.plugin_manager.make_parser(fabric_dir)
        self.fabric = parse(fabric_dir)
        self.geometry_generator = GeometryGenerator(self.fabric)
        self.plugin_manager.notify_fabric_loaded(self)

    def add_list_to_matrix(
        self, list_file: Path, matrix: Path, preserve_list_order: bool = False
    ) -> None:
        """Convert a `.list` switch matrix file into a `.csv` file.

        Parameters
        ----------
        list_file : Path
            List data to be converted.
        matrix : Path
            Destination `.csv` file (created or overwritten).
        preserve_list_order : bool
            Keep the mux-input order (MSB-first) so the conversion is
            order-faithful; otherwise the reader falls back to column order.
            Defaults to False.
        """
        SwitchMatrix.from_file(
            list_file, list_file.stem, preserve_list_order=preserve_list_order
        ).to_csv_file(matrix, matrix.stem)

    def add_matrix_to_list(
        self, matrix: Path, list_file: Path, preserve_list_order: bool = False
    ) -> None:
        """Convert a `.csv` switch matrix file into a `.list` file.

        Parameters
        ----------
        matrix : Path
            CSV matrix data to be converted.
        list_file : Path
            Destination `.list` file (created or overwritten).
        preserve_list_order : bool
            Keep the cell-encoded mux-input order so the conversion is
            order-faithful; otherwise the reader falls back to column order.
            Defaults to False.
        """
        SwitchMatrix.from_file(
            matrix, matrix.stem, preserve_list_order=preserve_list_order
        ).to_list_file(list_file)

    def _require_tile(self, tile_name: str) -> Tile:
        """Look up `tile_name` and reject it if it names a supertile.

        Parameters
        ----------
        tile_name : str
            Name of the tile to look up.

        Returns
        -------
        Tile
            The tile object.

        Raises
        ------
        TypeError
            If `tile_name` refers to a supertile rather than a tile.
        """
        found = self.fabric.get_tile_by_name(tile_name)
        if not isinstance(found, Tile):
            raise TypeError(f"{tile_name!r} is a supertile, not a tile.")
        return found

    def gen_switch_matrix(self, tile_name: str) -> None:
        """Generate switch matrix RTL for the specified tile.

        Using 'gen_tile_switch_matrix' defined in 'fabric_gen.py'.

        Parameters
        ----------
        tile_name : str
            Name of the tile for which the switch matrix will be generated.

        """
        tile = self._require_tile(tile_name)
        switch_matrix_debug_signal = get_context().switch_matrix_debug_signal
        logger.info(
            f"Generate switch matrix debug signals: {switch_matrix_debug_signal}"
        )
        gen_tile_switch_matrix(
            self.writer,
            tile,
            switch_matrix_debug_signal,
            multiplexer_style=self.fabric.multiplexer_style,
            default_pip_delay=self.fabric.generate_delay_in_switch_matrix,
        )

    def gen_tile(
        self,
        tile_name: str,
        frame_bit_per_row: int | None = None,
        max_frame_per_col: int | None = None,
        disable_user_clk: bool | None = None,
        config_bit_mode: ConfigBitMode | None = None,
    ) -> None:
        """Generate a tile based on its name.

        Using 'generate_tile' defined in 'fabric_gen.py'.

        Parameters
        ----------
        tile_name : str
            Name of the tile generated.
        frame_bit_per_row : int | None
            Override for the fabric's ``frame_bits_per_row``. If ``None``, the value
            from ``self.fabric`` is used.
        max_frame_per_col : int | None
            Override for the fabric's ``max_frames_per_col``. If ``None``, the value
            from ``self.fabric`` is used.
        disable_user_clk : bool | None
            Override for the fabric's ``disable_user_clk``. If ``None``, the value
            from ``self.fabric`` is used.
        config_bit_mode : ConfigBitMode | None
            Override for the fabric's ``config_bit_mode``. If ``None``, the value
            from ``self.fabric`` is used.

        """
        tile = self._require_tile(tile_name)
        generate_tile(
            self.writer,
            tile,
            frame_bit_per_row
            if frame_bit_per_row is not None
            else self.fabric.frame_bits_per_row,
            max_frame_per_col
            if max_frame_per_col is not None
            else self.fabric.max_frames_per_col,
            disable_user_clk
            if disable_user_clk is not None
            else self.fabric.disable_user_clk,
            config_bit_mode
            if config_bit_mode is not None
            else self.fabric.config_bit_mode,
        )

    def gen_super_tile(
        self,
        tile_name: str,
        frame_bit_per_row: int | None = None,
        max_frame_per_col: int | None = None,
        disable_user_clk: bool | None = None,
        config_bit_mode: ConfigBitMode | None = None,
    ) -> None:
        """Generate a super tile based on its name.

        Using 'generate_super_tile' defined in 'fabric_gen.py'.

        Parameters
        ----------
        tile_name : str
            Name of the super tile generated.
        frame_bit_per_row : int | None
            Override for the fabric's ``frame_bits_per_row``. If ``None``, the value
            from ``self.fabric`` is used.
        max_frame_per_col : int | None
            Override for the fabric's ``max_frames_per_col``. If ``None``, the value
            from ``self.fabric`` is used.
        disable_user_clk : bool | None
            Override for the fabric's ``disable_user_clk``. If ``None``, the value
            from ``self.fabric`` is used.
        config_bit_mode : ConfigBitMode | None
            Override for the fabric's ``config_bit_mode``. If ``None``, the value
            from ``self.fabric`` is used.
        """
        tile = self.fabric.get_super_tile_by_name(tile_name)
        generate_super_tile(
            self.writer,
            tile,
            frame_bit_per_row
            if frame_bit_per_row is not None
            else self.fabric.frame_bits_per_row,
            max_frame_per_col
            if max_frame_per_col is not None
            else self.fabric.max_frames_per_col,
            disable_user_clk
            if disable_user_clk is not None
            else self.fabric.disable_user_clk,
            config_bit_mode
            if config_bit_mode is not None
            else self.fabric.config_bit_mode,
            user_clk_side=self.fabric.user_clk_side,
        )

    def gen_super_tile_switch_matrix(self, tile_name: str) -> None:
        """Generate the switch matrix RTL for a supertile.

        Only has an effect when the supertile directory contains a
        `supertile_matrix.csv` or `supertile_matrix.list` file.  If no such
        file exists the call is a no-op.

        Parameters
        ----------
        tile_name : str
            Name of the super tile.
        """
        tile = self.fabric.get_super_tile_by_name(tile_name)
        gen_super_tile_switch_matrix(
            self.writer,
            tile,
            multiplexer_style=self.fabric.multiplexer_style,
            default_pip_delay=self.fabric.generate_delay_in_switch_matrix,
        )

    def gen_super_tile_config_mem(self, tile_name: str) -> None:
        """Generate the ConfigMem RTL for a supertile.

        Uses the free slots in the master tile's frame space to place the
        supertile SM and BEL config bits.  No-op when the supertile has no
        config bits.

        Parameters
        ----------
        tile_name : str
            Name of the super tile.

        Raises
        ------
        ValueError
            If its master is not a tile, or if the master's mapping is not
            generated yet.
        """
        tile = self.fabric.get_super_tile_by_name(tile_name)
        if tile.total_config_bits <= 0:
            logger.info(f"{tile_name} has no configuration bits of its own")
            return
        mx, my = tile.get_master_tile_coords()
        master_tile = tile.tile_at(mx, my)
        # tile_map holds a copy; the memory lives on the tile type.
        master_type = self.fabric.get_tile_by_name(master_tile.name)
        if not isinstance(master_type, Tile):
            raise ValueError(  # noqa: TRY004 - a fabric definition error, not a caller type error
                f"{master_tile.name}, the master tile of {tile_name}, is a "
                "supertile; a supertile cannot be the master of another."
            )
        master = master_type.config_mem
        if master.config_bits != master_type.global_config_bits:
            # An ungenerated master reads as all free crosspoints.
            raise ValueError(
                f"{master_tile.name}, the master tile of {tile_name}, maps "
                f"{master.config_bits} of its {master_type.global_config_bits} "
                "configuration bits. Generate its mapping before the "
                "supertile takes the crosspoints it leaves free."
            )
        generate_super_tile_config_mem(
            self.writer,
            tile,
            master,
            config_bit_mode=self.fabric.config_bit_mode,
        )

    def gen_fabric(self) -> None:
        """Generate the entire fabric layout.

        Via 'generate_fabric' defined in 'fabric_gen.py'.
        """
        generate_fabric(self.writer, self.fabric)

    def gen_geometry(self, geom_padding: int = 8) -> None:
        """Generate geometry based on the fabric data and save it to CSV.

        Parameters
        ----------
        geom_padding : int
            Padding value for geometry generation, by default 8.
        """
        self.geometry_generator.generate_geometry(geom_padding)
        self.geometry_generator.save_to_csv(self.writer.out_file_name)

    def gen_top_wrapper(self) -> None:
        """Generate the top wrapper for the fabric.

        Using 'generate_top_wrapper' defined in 'fabric_gen.py'.
        """
        generate_top_wrapper(self.writer, self.fabric)

    def gen_bitstream_spec(self) -> dict:
        """Generate the bitstream specification object.

        Returns
        -------
        dict
            Bitstream specification object generated by 'fabricGenerator'.
        """
        return generate_bitstream_spec(self.fabric)

    def gen_routing_model(
        self,
        tool: str | None = None,
        delay_model: FABulousTimingModelInterface | None = None,
        target: TimingModelTarget = TimingModelTarget.BOTH,
    ) -> dict[str, str | bytes]:
        """Generate the place-and-route model for the loaded fabric.

        Parameters
        ----------
        tool : str | None
            The place-and-route backend to generate for. Defaults to None,
            which selects the project's `pnr_backend` setting.
        delay_model : FABulousTimingModelInterface | None
            Timing model interface providing real delays. Defaults to None,
            which generates an untimed model.
        target : TimingModelTarget
            Which delays to take from `delay_model`: pips, BELs, or both.
            Defaults to both. Ignored without a delay model.

        Returns
        -------
        dict[str, str | bytes]
            The model's file names mapped to their content.
        """
        provider = self.plugin_manager.make_pnr_model(
            tool, timed=delay_model is not None
        )
        return provider.generate(self.fabric, delay_model, target)

    def get_bels(self) -> list[Bel]:
        """Return all unique Bels within a fabric.

        Returns
        -------
        list[Bel]
            List of all unique Bel objects in the fabric.
        """
        return self.fabric.get_all_unique_bels()

    @overload
    def get_tile(
        self, tile_name: str, raises_on_miss: Literal[True]
    ) -> Tile | SuperTile: ...

    @overload
    def get_tile(
        self, tile_name: str, raises_on_miss: Literal[False] = False
    ) -> Tile | SuperTile | None: ...

    def get_tile(
        self, tile_name: str, raises_on_miss: bool = False
    ) -> Tile | SuperTile | None:
        """Return 'Tile' or 'SuperTile' object based on 'tile_name'.

        Parameters
        ----------
        tile_name : str
            Name of the Tile.
        raises_on_miss : bool
            Whether to raise an error if the tile is not found, by default 'False'.

        Returns
        -------
        Tile | SuperTile | None
            'Tile' or 'SuperTile' object based on tile name, or 'None' if not found.

        Raises
        ------
        KeyError
            If the tile specified by 'tile_name' is not found and 'raises_on_miss'
            is 'True'.
        """
        try:
            return self.fabric.get_tile_by_name(tile_name)
        except KeyError as e:
            if raises_on_miss:
                raise KeyError from e
            return None

    def get_tiles(self) -> Iterable[Tile]:
        """Return all Tiles within a fabric.

        Returns
        -------
        Iterable[Tile]
            Collection of all Tile objects in the fabric.
        """
        return self.fabric.tile_dic.values()

    @overload
    def get_super_tile(
        self, tile_name: str, raises_on_miss: Literal[True]
    ) -> SuperTile: ...

    @overload
    def get_super_tile(
        self, tile_name: str, raises_on_miss: Literal[False] = False
    ) -> SuperTile | None: ...

    def get_super_tile(
        self, tile_name: str, raises_on_miss: bool = False
    ) -> SuperTile | None:
        """Return 'SuperTile' object based on 'tile_name'.

        Parameters
        ----------
        tile_name : str
            Name of the SuperTile.
        raises_on_miss : bool
            Whether to raise an error if the supertile is not found, by default 'False'.

        Returns
        -------
        SuperTile | None
            SuperTile object based on tile name, or None if not found.

        Raises
        ------
        KeyError
            If the supertile specified by 'tile_name' is not found and 'raises_on_miss'
            is 'True'.
        """
        try:
            return self.fabric.get_super_tile_by_name(tile_name)
        except KeyError as e:
            if raises_on_miss:
                raise KeyError from e
            return None

    def get_super_tiles(self) -> Iterable[SuperTile]:
        """Return all SuperTiles within a fabric.

        Returns
        -------
        Iterable[SuperTile]
            Collection of all SuperTile objects in the fabric.
        """
        return self.fabric.super_tile_dic.values()

    def generate_user_design_top_wrapper(
        self, user_design: Path, top_wrapper: Path
    ) -> None:
        """Generate the top wrapper for the user design.

        Parameters
        ----------
        user_design : Path
            Path to the user design file.
        top_wrapper : Path
            Path to the output top wrapper file.
        """
        generate_user_design_top_wrapper(self.fabric, user_design, top_wrapper)

    def gen_io_bel_for_tile(self, tile_name: str) -> list[Bel]:
        """Generate the IO BELs for the generative IOs of a tile.

        Config Access Generative IOs will be a separate Bel.
        Updates the tile_dic with the generated IO BELs.

        Parameters
        ----------
        tile_name : str
            Name of the tile to generate IO Bels.

        Returns
        -------
        list[Bel]
            The bel object representing the generative IOs.

        Raises
        ------
        ValueError
            In case of an invalid IO type for generative IOs.
            If the number of config access ports does not match the number of
            config bits.
        """
        tile = self._require_tile(tile_name)
        bels: list[Bel] = []

        suffix = self.writer.file_extension.removeprefix(".")

        gios = [gio for gio in tile.gen_ios if not gio.config_access]
        gio_config_access = [gio for gio in tile.gen_ios if gio.config_access]

        if gios:
            bel_path = tile.tile_dir.parent / f"{tile.name}_GenIO.{suffix}"
            bels.append(gen_io_bel(gios, bel_path, True))
        if gio_config_access:
            bel_path = tile.tile_dir.parent / f"{tile.name}_ConfigAccess_GenIO.{suffix}"
            bels.append(gen_io_bel(gio_config_access, bel_path, True))

        # update fabric tile_dic with generated IO BELs
        if self.fabric.tile_dic.get(tile_name):
            self.fabric.tile_dic[tile_name].bels += bels
        elif not self.fabric.unused_tile_dic[tile_name].bels:
            logger.warning(
                f"Tile {tile_name} is not used in fabric, but defined in fabric.csv."
            )
            self.fabric.unused_tile_dic[tile_name].bels += bels
        else:
            logger.error(
                f"Tile {tile_name} is not defined in fabric, please add to fabric.csv."
            )
            raise ValueError

        # update bels on all tiles in fabric.tile
        for row in self.fabric.tile:
            for tile in row:
                if tile and tile.name == tile_name:
                    tile.bels += bels

        return bels

    def gen_fabric_io_bels(self) -> None:
        """Generate the IO BELs for the generative IOs of the fabric."""
        for tile in self.fabric.tile_dic.values():
            if tile.gen_ios:
                logger.info(f"Generating IO BELs for tile {tile.name}")
                self.gen_io_bel_for_tile(tile.name)

    def gen_io_pin_order_config(
        self,
        tile: Tile | SuperTile,
        outfile: Path,
        prefix: str = "",
        *,
        external_port_side: Side = Side.SOUTH,
    ) -> None:
        """Generate IO pin order configuration YAML for a tile or super tile.

        Parameters
        ----------
        tile : Tile | SuperTile
            The fabric element for which to generate the configuration.
        outfile : Path
            Output YAML path.
        prefix : str
            Prefix to add to port names.
        external_port_side : Side
            Side used for BEL external ports when no fabric placement context
            is available.
        """
        generate_io_pin_order_config(
            tile,
            outfile,
            fabric=self.fabric,
            prefix=prefix,
            external_port_side=external_port_side,
        )

    @property
    def tile_flow_cls(self) -> type[FABulousTileMacroFlow]:
        """The tile macro flow for the project's HDL language.

        Raises
        ------
        ValueError
            If no tile macro flow exists for the writer's HDL.
        """
        match self.writer.hdl_type:
            case HDLType.VERILOG:
                return FABulousTileVerilogMacroFlow
            case HDLType.VHDL:
                return FABulousTileVHDLMacroFlow
            case other:
                raise ValueError(f"No tile macro flow for {other.value}")

    @property
    def fabric_flow_cls(self) -> type[FABulousFabricMacroFlow]:
        """The fabric stitching flow for the project's HDL language.

        Raises
        ------
        ValueError
            If no fabric stitching flow exists for the writer's HDL.
        """
        match self.writer.hdl_type:
            case HDLType.VERILOG:
                return FABulousFabricMacroFlow
            case HDLType.VHDL:
                return FABulousFabricVHDLMacroFlow
            case other:
                raise ValueError(f"No fabric macro flow for {other.value}")

    def gen_tile_macro(
        self,
        tile_dir: Path,
        io_pin_config: Path,
        out_folder: Path,
        pdk: str | None = None,
        pdk_root: Path | None = None,
        *,
        final_view: Path | None = None,
        optimisation: OptMode = OptMode.BALANCE,
        base_config_path: Path | None = None,
        config_override_path: Path | None = None,
        custom_config_overrides: dict | None = None,
        frm: str | None = None,
        run_tag: str | None = None,
        last_run: bool = False,
    ) -> None:
        """Run the macro flow to harden a tile, in the project's HDL language.

        `frm`, `run_tag` and `last_run` go to `start_flow`, as in
        `fabric_stitching`. `last_run` picks the newest run under
        `macro/<optimisation>/runs`. `pdk` and `pdk_root` work as in
        `fabric_stitching`.
        """
        pdk, pdk_root = _resolve_pdk(pdk, pdk_root)
        logger.info(f"PDK root: {pdk_root}")
        logger.info(f"PDK: {pdk}")
        logger.info(f"Output folder: {out_folder.resolve()}")
        flow = self.tile_flow_cls(
            self.fabric.get_tile_by_name(tile_dir.name),
            io_pin_config,
            optimisation,
            pdk=pdk,
            pdk_root=pdk_root,
            base_config_path=base_config_path,
            override_config_path=config_override_path,
            **custom_config_overrides or {},
        )
        result = start_flow(flow, frm=frm, run_tag=run_tag, last_run=last_run)
        if final_view:
            logger.info(f"Saving final view to {final_view}")
            result.save_snapshot(final_view)
        else:
            logger.info(
                f"Saving final views for FABulous to {out_folder / 'final_views'}"
            )
            result.save_snapshot(out_folder / "final_views")
        logger.info("Macro flow completed.")

    def fabric_stitching(
        self,
        tile_macro_paths: dict[str, Path],
        fabric_path: Path,
        out_folder: Path,
        pdk: str | None = None,
        pdk_root: Path | None = None,
        *,
        base_config_path: Path | None = None,
        config_override_path: Path | None = None,
        frm: str | None = None,
        run_tag: str | None = None,
        last_run: bool = False,
        **custom_config_overrides: dict,
    ) -> None:
        """Run the stitching flow to assemble tile macros into a fabric-level GDS.

        Parameters
        ----------
        tile_macro_paths : dict[str, Path]
            Dictionary mapping tile names to their macro output directories.
        fabric_path : Path
            Path to the fabric-level HDL file.
        out_folder : Path
            Output directory for the stitched fabric.
        pdk : str | None
            PDK name to use. Leave `pdk` and `pdk_root` unset to use the
            project PDK, which is installed via ciel if needed. A PDK passed
            here is used as is.
        pdk_root : Path | None
            Path to PDK root directory.
        base_config_path : Path | None
            Path to base configuration YAML file.
        config_override_path : Path | None
            Additional configuration overrides.
        frm : str | None
            LibreLane step ID to start from. With `run_tag` or `last_run`, the
            selected run is forked: `frm` gets the input state it had there and
            runs in a new run directory. Without either, it starts a new run with
            an empty state and fails on its first missing input.
        run_tag : str | None
            Run directory under `out_folder/runs` to fork with `frm`, or to create
            or resume without it.
        last_run : bool
            Select the newest run under `out_folder/runs`. Setting `run_tag` too
            raises `FlowException`.
        **custom_config_overrides : dict
            software configuration overrides.
        """
        pdk, pdk_root = _resolve_pdk(pdk, pdk_root)
        logger.info(f"PDK root: {pdk_root}")
        logger.info(f"PDK: {pdk}")
        logger.info(f"Output folder: {out_folder.resolve()}")

        flow = self.fabric_flow_cls(
            fabric=self.fabric,
            fabric_hdl_paths=[fabric_path],
            tile_macro_dirs=tile_macro_paths,
            base_config_path=base_config_path,
            config_override_path=config_override_path,
            design_dir=out_folder,
            pdk_root=pdk_root,
            pdk=pdk,
            **custom_config_overrides,
        )
        result = start_flow(flow, frm=frm, run_tag=run_tag, last_run=last_run)
        logger.info(f"Saving final views for FABulous to {out_folder / 'final_views'}")
        result.save_snapshot(out_folder / "final_views")
        logger.info("Stitching flow completed.")

    def full_fabric_automation(
        self,
        project_dir: Path,
        out_folder: Path,
        pdk: str | None = None,
        pdk_root: Path | None = None,
        *,
        base_config_path: Path | None = None,
        config_override_path: Path | None = None,
        tile_opt_config: Path | None = None,
        nlp_only: bool = False,
        nlp_area_margin: float = 0.05,
        **config_overrides: dict,
    ) -> None:
        """Run the full optimisation flow and stitch the fabric-level GDS.

        `pdk` and `pdk_root` work as in `fabric_stitching`.
        """
        pdk, pdk_root = _resolve_pdk(pdk, pdk_root)
        logger.info(f"PDK root: {pdk_root}")
        logger.info(f"PDK: {pdk}")
        logger.info(f"Output folder: {out_folder.resolve()}")
        config_args = {
            "FABULOUS_PROJ_DIR": str(project_dir.resolve()),
            "DESIGN_NAME": self.fabric.name,
            "FABULOUS_NLP_ONLY": nlp_only,
            "FABULOUS_NLP_AREA_MARGIN": nlp_area_margin,
        }
        if tile_opt_config is not None:
            config_args["TILE_OPT_INFO"] = str(tile_opt_config)
        configs = [
            i
            for i in [
                config_args,
                base_config_path,
                config_override_path,
                config_overrides,
            ]
            if i is not None
        ]
        flow = FABulousFabricOptimisationFlow(
            configs,
            fabric=self.fabric,
            name=self.fabric.name,
            design_dir=str(out_folder.resolve()),
            pdk=pdk,
            pdk_root=str(pdk_root.resolve()),
        )
        result = flow.start()
        final_views = out_folder / "final_views"
        logger.info(f"Saving final views for FABulous to {final_views}")
        result.save_snapshot(final_views)
        tile_opt_summary = flow.config.get("TILE_OPT_INFO")
        if tile_opt_summary is not None:
            summary_src = Path(tile_opt_summary)
            summary_dst = final_views / summary_src.name
            logger.info(f"Copying tile optimisation summary to {summary_dst}")
            shutil.copyfile(summary_src, summary_dst)
        logger.info("Stitching flow completed.")

    def timing_model_interface(
        self,
        mode: str,
        debug: bool,
        manual_config: TimingModelConfig | None = None,
        tool: str | None = None,
        *,
        target: TimingModelTarget = TimingModelTarget.BOTH,
    ) -> tuple[TimingModelConfig, dict[str, str | bytes]]:
        """Initialise the timing model and generate a timed place-and-route model.

        Parameters
        ----------
        mode : str
            The mode in which to run the timing model interface.
        debug : bool
            Whether to enable debug mode for the timing model interface,
            which may provide more verbose logging.
        manual_config : TimingModelConfig | None
            Optional manual configuration for the timing model interface.
            If provided, this configuration will be used instead of the default
            PDK-based configuration.
        tool : str | None
            The place-and-route backend to generate for. Defaults to None,
            which selects the project's `pnr_backend` setting.
        target : TimingModelTarget
            Characterize pip timing, BEL timing, or both, by default both.

        Returns
        -------
        tuple[TimingModelConfig, dict[str, str | bytes]]
            The configuration used for the timing model interface, and the
            backend's model files mapped to their content.

        Raises
        ------
        ValueError
            If no default timing model configuration is available for the
            current PDK and no manual configuration is provided.
        """
        pdk: str | None = get_context().pdk
        # The default configuration reads PDK files, so the PDK must be active
        # before the paths below resolve its variant symlink.
        if manual_config is None:
            get_context().check_pdk()
        pdk_root: Path | None = get_context().pdk_root

        match pdk, pdk_root:
            case "ihp-sg13g2" as pdk_name, Path() as root:
                pdk_dir = Path.resolve(root / pdk_name).absolute()
                liberty_files: Path = (
                    pdk_dir
                    / "libs.ref/sg13g2_stdcell/lib/sg13g2_stdcell_typ_1p20V_25C.lib"
                )
                techmap_files: list[Path] = [
                    pdk_dir / "libs.tech/librelane/sg13g2_stdcell/latch_map.v",
                    pdk_dir / "libs.tech/librelane/sg13g2_stdcell/tribuff_map.v",
                ]
                min_buf_cell_and_ports: str = "sg13g2_buf_1 A X"

            case "ihp-sg13cmos5l" as pdk_name, Path() as root:
                pdk_dir = Path.resolve(root / pdk_name).absolute()
                liberty_files: Path = (
                    pdk_dir
                    / "libs.ref/sg13cmos5l_stdcell/lib"
                    / "sg13cmos5l_stdcell_typ_1p20V_25C.lib"
                )
                techmap_files: list[Path] = [
                    pdk_dir / "libs.tech/librelane/sg13cmos5l_stdcell/latch_map.v",
                    pdk_dir / "libs.tech/librelane/sg13cmos5l_stdcell/tribuff_map.v",
                ]
                min_buf_cell_and_ports: str = "sg13cmos5l_buf_1 A X"

            case ("sky130A" | "sky130B") as pdk_name, Path() as root:
                pdk_dir = Path.resolve(root / pdk_name).absolute()
                liberty_files: Path = (
                    pdk_dir
                    / "libs.ref/sky130_fd_sc_hd/lib/sky130_fd_sc_hd__tt_025C_1v80.lib"
                )
                techmap_files: list[Path] = [
                    pdk_dir / "libs.tech/openlane/sky130_fd_sc_hd/latch_map.v",
                    pdk_dir / "libs.tech/openlane/sky130_fd_sc_hd/tribuff_map.v",
                ]
                min_buf_cell_and_ports: str = "sky130_fd_sc_hd__buf_1 A X"

            case (("ihp-sg13g2" | "ihp-sg13cmos5l" | "sky130A" | "sky130B"), None):
                raise ValueError(
                    f"PDK {pdk} has a default timing model configuration, but no "
                    f"PDK root is set to resolve its files against."
                )

            case _:
                if manual_config is None:
                    raise ValueError(
                        f"No default timing model configuration for PDK {pdk}. "
                        f"Please provide a manual configuration or add "
                        f"defaults for this PDK."
                    )

        # Allow manual configuration to override defaults for flexibility, but default
        # to PDK-based configuration if not provided.
        if manual_config is not None:
            iconfig = manual_config
            logger.info("Using manual timing model configuration.")
        else:
            iconfig = TimingModelConfig(
                project_dir=get_context().proj_dir,
                liberty_files=liberty_files,
                techmap_files=techmap_files,
                pdk_name=pdk,
                min_buf_cell_and_ports=min_buf_cell_and_ports,
                synth_executable=get_context().yosys_path,
                synth_program=TimingModelSynthTools.YOSYS,
                sta_executable=get_context().opensta_path,
                sta_program=TimingModelStaTools.OPENSTA,
                mode=TimingModelMode(mode),
                debug=debug,
            )

        ftmi = FABulousTimingModelInterface(config=iconfig, fabric=self.fabric)

        return iconfig, self.gen_routing_model(
            tool=tool, delay_model=ftmi, target=target
        )
