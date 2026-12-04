"""Config-driven LibreLane plugin adapter for the FABulous tile flow."""

from collections.abc import Iterable
from decimal import Decimal
from pathlib import Path
from typing import Literal

from librelane.config.config import Config
from librelane.config.variable import Variable
from librelane.flows.flow import FlowException
from librelane.flows.sequential import SequentialFlow
from librelane.state.state import State
from librelane.steps.step import Step
from loguru import logger

from fabulous.custom_exception import (
    InvalidSupertileDefinition,
    InvalidTileDefinition,
)
from fabulous.fabric_definition.define import (
    FRAME_BITS_PER_ROW,
    MAX_FRAMES_PER_COL,
    ConfigBitMode,
    MultiplexerStyle,
    Origin,
    Side,
)
from fabulous.fabric_definition.supertile import SuperTile
from fabulous.fabric_definition.tile import Tile
from fabulous.fabric_generator.code_generator.code_generator_Verilog import (
    VerilogCodeGenerator,
)
from fabulous.fabric_generator.gds_generator.flows.tile_macro_flow import (
    FABulousTileVerilogMacroFlow,
)
from fabulous.fabric_generator.gds_generator.gen_io_pin_config_yaml import (
    generate_IO_pin_order_config,
)
from fabulous.fabric_generator.gds_generator.helper import (
    get_pitch,
    get_routing_obstructions,
    round_die_area,
)
from fabulous.fabric_generator.gds_generator.registry import register_flow
from fabulous.fabric_generator.gds_generator.steps.tile_area_opt import OptMode
from fabulous.fabric_generator.gds_generator.steps.tile_IO_placement import (
    FABULOUS_ORIGIN_VAR,
)
from fabulous.fabric_generator.gen_fabric.gen_configmem import (
    generate_tile_config_mem,
)
from fabulous.fabric_generator.gen_fabric.gen_switchmatrix import genTileSwitchMatrix
from fabulous.fabric_generator.gen_fabric.gen_tile import (
    generateSuperTile,
    generateTile,
)
from fabulous.fabric_generator.parser.parse_csv import parse_tile_from_dir
from fabulous.fabulous_settings import get_context, init_context


@register_flow
class FABulousTile(SequentialFlow):
    """Drop-in replacement for `librelane_plugin_fabulous.FABulousTile`."""

    Steps = FABulousTileVerilogMacroFlow.Steps

    config_vars = FABulousTileVerilogMacroFlow.config_vars + [
        Variable(
            "FABULOUS_TILE_DIR",
            list[Path],
            "Path to the tile directory containing the tile CSV "
            "(`<tile_name>.csv`) and its associated Verilog sources. "
            "Declared as `list[Path]` so LibreLane's `dir::.` / `refg::` "
            "resolvers validate cleanly; only the first element is used.",
        ),
        Variable(
            "FABULOUS_EXTERNAL_SIDE",
            Literal["N", "E", "S", "W"] | None,
            "The side of the macro at which the external pins are placed. "
            "The pin-ordering YAML is generated from the tile's position in "
            "the parent fabric when available, so this value is a fallback for "
            "standalone plugin tile runs.",
        ),
        Variable(
            "FABULOUS_SUPERTILE",
            bool | None,
            "If true, `FABULOUS_TILE_DIR` refers to a super tile and the "
            "flow generates a super-tile wrapper in addition to the "
            "per-subtile Verilog.",
            default=False,
        ),
        Variable(
            "FABULOUS_CONFIG_BIT_MODE",
            ConfigBitMode,
            "Config-bit storage mode used when regenerating the tile switch "
            "matrix and config memory. Must match the parent fabric; the "
            "standalone tile flow has no fabric to read it from.",
            default=ConfigBitMode.FRAME_BASED,
        ),
        Variable(
            "FABULOUS_MULTIPLEXER_STYLE",
            MultiplexerStyle,
            "Multiplexer implementation style used when regenerating the tile "
            "switch matrix. Must match the parent fabric.",
            default=MultiplexerStyle.CUSTOM,
        ),
        FABULOUS_ORIGIN_VAR,
    ]

    gating_config_vars = FABulousTileVerilogMacroFlow.gating_config_vars

    def run(
        self,
        initial_state: State,
        frm: str | None = None,
        to: str | None = None,
        skip: Iterable[str] | None = None,
        reproducible: str | None = None,
        **kwargs: object,
    ) -> tuple[State, list[Step]]:
        """Prepare FABulous inputs, then run the tile macro pipeline."""
        tile_dir_entries = self.config["FABULOUS_TILE_DIR"]
        if not tile_dir_entries:
            raise FlowException("FABULOUS_TILE_DIR is empty")
        tile_dir = Path(tile_dir_entries[0]).resolve()
        if not tile_dir.is_dir():
            raise FlowException(f"FABULOUS_TILE_DIR={tile_dir} is not a directory")
        user_pin_yaml = self.config.get("FABULOUS_IO_PIN_ORDER_CFG")
        if user_pin_yaml is not None and not Path(user_pin_yaml).is_file():
            raise FlowException(
                f"FABULOUS_IO_PIN_ORDER_CFG={user_pin_yaml} is not a file"
            )

        init_context(api_mode=True)

        tile_name = self.config.get("DESIGN_NAME") or tile_dir.name
        is_supertile = bool(self.config.get("FABULOUS_SUPERTILE", False))

        origin = Origin(self.config["FABULOUS_ORIGIN"])
        if origin is Origin.TOP_LEFT:
            logger.warning(
                "Deprecation warning: FABULOUS_ORIGIN is TOP_LEFT. FABulous 3.0 "
                "places the origin at the bottom left for every fabric and drops "
                "this option. Set FABULOUS_ORIGIN to BOTTOM_LEFT once the parent "
                "fabric sets TopLeftOrigin,FALSE."
            )

        # A chain tile must not read a stale mapping left by a frame-based run.
        config_bit_mode = ConfigBitMode(self.config["FABULOUS_CONFIG_BIT_MODE"])
        try:
            tile = parse_tile_from_dir(
                tile_dir,
                tile_name,
                is_supertile,
                config_bit_mode=config_bit_mode,
                frame_bits_per_row=FRAME_BITS_PER_ROW,
                max_frames_per_col=MAX_FRAMES_PER_COL,
                origin=origin,
            )
        except (
            FileNotFoundError,
            InvalidTileDefinition,
            InvalidSupertileDefinition,
        ) as exc:
            raise FlowException(str(exc)) from exc

        multiplexer_style = MultiplexerStyle(self.config["FABULOUS_MULTIPLEXER_STYLE"])
        writer = VerilogCodeGenerator()
        _emit_tile_verilog(
            writer,
            tile,
            tile_dir,
            config_bit_mode=config_bit_mode,
            multiplexer_style=multiplexer_style,
        )

        external_side_value = self.config.get("FABULOUS_EXTERNAL_SIDE")
        try:
            external_port_side = (
                Side.SOUTH if external_side_value is None else Side(external_side_value)
            )
        except ValueError as exc:
            raise FlowException(
                f"Invalid FABULOUS_EXTERNAL_SIDE={external_side_value!r}"
            ) from exc

        # Without a fabric only the CSV order is known, so prefer a pin file
        # written with the fabric.
        tile_pin_yaml = tile_dir / "io_pin_order.yaml"
        if user_pin_yaml is not None:
            pin_yaml = Path(user_pin_yaml)
        elif tile_pin_yaml.is_file():
            pin_yaml = tile_pin_yaml
        elif self.run_dir is None:
            raise FlowException("Flow run directory is not set.")
        else:
            pin_yaml = Path(self.run_dir) / "io_pin_order.yaml"
            logger.warning(
                f"No {tile_pin_yaml}; generating the pin order of {tile_name} from "
                "its tile CSV, which may not line up with its neighbours. Run "
                "`gen_all_io_pin_config` in the project to generate it with the "
                "fabric's channel order."
            )
            generate_IO_pin_order_config(
                tile,
                pin_yaml,
                external_port_side=external_port_side,
            )
        logger.info(f"Using IO pin order {pin_yaml}")

        file_list = [str(f) for f in self.config.get("VERILOG_FILES", []) or []]
        if isinstance(tile, SuperTile):
            concrete_tiles = list(tile.tiles)
            generated_files = [tile_dir / f"{tile.name}.v"]
        else:
            concrete_tiles = [tile]
            generated_files = []

        for concrete_tile in concrete_tiles:
            concrete_tile_dir = concrete_tile.tileDir.parent
            generated_files.extend(
                [
                    concrete_tile_dir / f"{concrete_tile.name}.v",
                    concrete_tile_dir / f"{concrete_tile.name}_switch_matrix.v",
                    concrete_tile_dir / f"{concrete_tile.name}_ConfigMem.v",
                ]
            )
            for bel in concrete_tile.bels:
                file_list.append(str(bel.src))

        file_list.extend(str(f) for f in generated_files if f.exists())
        file_list = list(dict.fromkeys(file_list))
        if models_pack := get_context().models_pack:
            file_list.append(str(models_pack.resolve()))

        if isinstance(tile, SuperTile):
            logical_width = tile.max_width
            logical_height = tile.max_height
        else:
            logical_width = 1
            logical_height = 1

        self.config = self.config.copy(
            DESIGN_NAME=tile_name,
            VERILOG_FILES=file_list,
            FABULOUS_IO_PIN_ORDER_CFG=str(pin_yaml),
            FABULOUS_TILE_LOGICAL_WIDTH=logical_width,
            FABULOUS_TILE_LOGICAL_HEIGHT=logical_height,
            FABULOUS_OPT_MODE=OptMode.NO_OPT,
        )

        self.config = _apply_tile_die_area_config(self.config, tile)
        self.config = round_die_area(self.config)

        if self.config.get("ROUTING_OBSTRUCTIONS") is None:
            self.config = self.config.copy(
                ROUTING_OBSTRUCTIONS=get_routing_obstructions(self.config)
            )

        return super().run(
            initial_state,
            frm=frm,
            to=to,
            skip=skip,
            reproducible=reproducible,
            **kwargs,
        )


# PIP delay only annotates the switch-matrix for simulation timing; it does not
# affect the hardened macro, so it is fixed here rather than exposed as config.
_SWITCH_MATRIX_PIP_DELAY = 80


def _emit_tile_verilog(
    writer: VerilogCodeGenerator,
    tile: Tile | SuperTile,
    tile_dir: Path,
    config_bit_mode: ConfigBitMode,
    multiplexer_style: MultiplexerStyle,
) -> None:
    """Generate switch-matrix, config-mem, and tile Verilog into `tile_dir`."""
    if isinstance(tile, SuperTile):
        for sub_tile in tile.tiles:
            sub_dir = sub_tile.tileDir.parent
            _emit_regular_tile_verilog(
                writer,
                sub_tile,
                sub_dir,
                config_bit_mode,
                multiplexer_style,
            )
        writer.outFileName = tile_dir / f"{tile.name}.v"
        generateSuperTile(
            writer,
            tile,
            disable_user_clk=True,
            config_bit_mode=config_bit_mode,
        )
        return

    _emit_regular_tile_verilog(
        writer,
        tile,
        tile_dir,
        config_bit_mode,
        multiplexer_style,
    )


def _emit_regular_tile_verilog(
    writer: VerilogCodeGenerator,
    tile: Tile,
    tile_dir: Path,
    config_bit_mode: ConfigBitMode,
    multiplexer_style: MultiplexerStyle,
) -> None:
    """Generate Verilog artefacts for one concrete tile."""
    switch_matrix_debug_signal = get_context().switch_matrix_debug_signal

    writer.outFileName = tile_dir / f"{tile.name}_switch_matrix.v"
    genTileSwitchMatrix(
        writer,
        tile,
        switch_matrix_debug_signal,
        multiplexer_style=multiplexer_style,
        default_pip_delay=_SWITCH_MATRIX_PIP_DELAY,
    )
    generate_tile_config_mem(writer, tile, config_bit_mode=config_bit_mode)
    writer.outFileName = tile_dir / f"{tile.name}.v"
    generateTile(
        writer,
        tile,
        disable_user_clk=True,
        config_bit_mode=config_bit_mode,
    )


def _apply_tile_die_area_config(
    config: Config,
    tile_type: Tile | SuperTile,
) -> Config:
    """Populate plugin tile `DIE_AREA` using patchable local helper imports."""
    x_pitch, y_pitch = get_pitch(config)
    min_x, min_y = tile_type.get_min_die_area(
        x_pitch=x_pitch,
        y_pitch=y_pitch,
        x_pin_thickness_mult=config.get("IO_PIN_V_THICKNESS_MULT", Decimal(1)),
        y_pin_thickness_mult=config.get("IO_PIN_H_THICKNESS_MULT", Decimal(1)),
    )

    if config["FABULOUS_IGNORE_DEFAULT_DIE_AREA"] or config.get("DIE_AREA") is None:
        return config.copy(DIE_AREA=(0, 0, min_x, min_y))

    _, _, width, height = config["DIE_AREA"]
    if width < min_x or height < min_y:
        raise FlowException(
            f"DIE_AREA ({width}, {height}) is smaller than the "
            f"minimum required area ({min_x}, {min_y}) for the "
            f"tile {tile_type.name}. Please update the DIE_AREA "
        )
    return config
