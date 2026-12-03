"""Full automatic fabric flow with LP-based tile optimisation.

This flow uses non-Linear Programming (NLP) to optimize tile dimensions:
1. Compiles all tiles with 3 modes (balance, min-width, min-height) in parallel
2. Formulates LP problem to minimize total fabric perimeter as area proxy
3. Solves for optimal tile dimensions with row/column grid constraints
4. Recompiles tiles with optimal dimensions in parallel
5. Stitches all tiles into final fabric
"""

import json
import shutil
import traceback
from concurrent.futures import Future
from decimal import Decimal
from itertools import product
from pathlib import Path
from typing import Any

from librelane.common.misc import get_latest_file
from librelane.common.types import Path as LibrelanePath
from librelane.config.config import AnyConfigs, Config
from librelane.config.flow import flow_common_variables
from librelane.config.variable import Variable
from librelane.flows.classic import Classic
from librelane.flows.flow import Flow, FlowError, FlowException
from librelane.logging.logger import err, info
from librelane.state.design_format import DesignFormat
from librelane.state.state import State
from librelane.steps.openroad import Floorplan
from librelane.steps.step import Step

from fabulous.fabric_definition.define import HDLType
from fabulous.fabric_definition.fabric import Fabric
from fabulous.fabric_definition.supertile import SuperTile
from fabulous.fabric_definition.tile import Tile
from fabulous.fabric_generator.gds_generator.flows.fabric_macro_flow import (
    FABulousFabricMacroFlow,
    FABulousFabricVHDLMacroFlow,
)
from fabulous.fabric_generator.gds_generator.flows.tile_macro_flow import (
    FABulousTileMacroFlow,
    FABulousTileVerilogMacroFlow,
    FABulousTileVHDLMacroFlow,
)
from fabulous.fabric_generator.gds_generator.gen_io_pin_config_yaml import (
    generate_IO_pin_order_config,
)
from fabulous.fabric_generator.gds_generator.registry import register_flow
from fabulous.fabric_generator.gds_generator.steps.extract_pdk_info import (
    ExtractPDKInfo,
)
from fabulous.fabric_generator.gds_generator.steps.fabric_area_opt import (
    FabricAreaOptimisation,
)
from fabulous.fabric_generator.gds_generator.steps.tile_area_opt import OptMode
from fabulous.fabulous_settings import get_context
from fabulous.processpool import DillProcessPoolExecutor

configs = (
    Classic.config_vars
    + Floorplan.config_vars
    + flow_common_variables
    + FabricAreaOptimisation.config_vars
    + [
        Variable(
            "FABULOUS_NLP_ONLY",
            bool,
            description="Stop after NLP optimisation, skip recompilation and stitching",
            default=False,
        ),
    ]
)

WorkerResult = tuple[State | None, str | None, dict[str, float] | None]


def _extract_pin_min(flow: FABulousTileMacroFlow) -> dict[str, float]:
    """Extract pin minimum dimensions from flow config."""
    return {
        "fabulous__pin_min_width": float(flow.config["FABULOUS_PIN_MIN_WIDTH"]),
        "fabulous__pin_min_height": float(flow.config["FABULOUS_PIN_MIN_HEIGHT"]),
    }


def _run_tile_flow_worker(
    tile_type: Tile | SuperTile,
    io_pin_config: Path,
    optimisation: OptMode,
    base_config_path: Path,
    override_config_path: Path,
    pdk: str,
    pdk_root: Path,
    models_pack: Path | None,
    hdl_type: HDLType,
    design_dir: Path | None = None,
    **custom_config_overrides: object,
) -> WorkerResult:
    """Worker function to run a tile flow in a separate process.

    This function is called by ProcessPoolExecutor to compile tiles in parallel
    processes, avoiding GIL contention from blocking subprocess calls.

    Parameters
    ----------
    tile_type : Tile | SuperTile
        The tile to compile.
    io_pin_config : Path
        Path to the IO pin configuration YAML file.
    optimisation : OptMode
        The optimisation mode for tile compilation.
    base_config_path : Path
        Base configuration file path for the flow.
    override_config_path : Path
        Override configuration file path for the flow.
    pdk : str
        The PDK name to use for the flow.
    pdk_root : Path
        The root directory of the PDK.
    models_pack : Path | None
        Optional path to the models pack file required for compilation.
    hdl_type : HDLType
        The project's HDL language, used to select the Verilog or VHDL tile
        flow. Passed explicitly because the worker process cannot read the
        parent's context.
    design_dir : Path | None
        Override the flow's design directory. When `None`, the default
        `<tile>/macro/<opt_mode>` location is used.
    **custom_config_overrides : object
        Any software overrides for the flow configuration.

    Returns
    -------
    WorkerResult
        (compiled_state, error_trace, pin_min) for result processing.
    """
    flow: FABulousTileMacroFlow | None = None
    try:
        # Reconstruct the flow in the worker process with serializable data, picking the
        # tile flow that matches the project's HDL language. The language is passed in
        # explicitly because the worker process has no access to the parent's context.
        tile_flow_cls: type[FABulousTileMacroFlow] = (
            FABulousTileVHDLMacroFlow
            if hdl_type == HDLType.VHDL
            else FABulousTileVerilogMacroFlow
        )
        flow = tile_flow_cls(
            tile_type,
            io_pin_config,
            optimisation,
            pdk=pdk,
            pdk_root=pdk_root,
            models_pack_path=models_pack,
            base_config_path=base_config_path,
            override_config_path=override_config_path,
            design_dir=design_dir,
            **custom_config_overrides,
        )
        state: State = flow.start()
    except FlowError:
        if flow is not None and flow.run_dir is not None:
            latest_state = get_latest_file(flow.run_dir, "state_out.json")
            if latest_state is not None:
                recovered = State.loads(Path(latest_state).read_text(encoding="utf-8"))
                return recovered, traceback.format_exc(), _extract_pin_min(flow)
        return None, traceback.format_exc(), None
    else:
        return state, None, _extract_pin_min(flow)


@register_flow
class FABulousFabricOptimisationFlow(Flow):
    """Full automatic fabric flow with LP-optimized tile dimensions.

    This flow automatically:
    1. Compiles all tiles with 3 optimisation modes to explore dimension space
    2. Solves LP problem to find optimal dimensions minimizing fabric perimeter
    3. Recompiles tiles with optimal dimensions from LP solution
    4. Stitches all tiles into final fabric with minimal area
    """

    # A constructor argument, not a config variable: `Flow.start` dumps every
    # config value to `resolved.json`, and librelane's encoder handles only
    # dataclasses, which the `TilePort`s a fabric holds are not.
    fabric: Fabric

    Steps = [ExtractPDKInfo, FabricAreaOptimisation]

    config_vars = configs

    def __init__(
        self,
        config: AnyConfigs,
        *,
        fabric: Fabric,
        **kwargs: Any,  # noqa: ANN401
    ) -> None:
        super().__init__(config, **kwargs)
        self.fabric = fabric

    @staticmethod
    def _log_nlp_summary(nlp_state: State) -> None:
        """Log a summary table of NLP tile dimensions and utilization."""
        tile_areas = nlp_state.metrics.get("nlp__tile__area", {})
        stdcell_areas = nlp_state.metrics.get("nlp__tile__stdcell_area", {})
        total_area = nlp_state.metrics.get("nlp__total__area", 0)
        hdr = f"{'Tile':<20} {'Width':>10} {'Height':>10} {'Area':>12} {'Util':>8}"
        info(hdr)
        info("-" * len(hdr))
        for name, dims in tile_areas.items():
            w, h = float(dims[2]), float(dims[3])
            alloc_area = w * h
            sc = stdcell_areas.get(name, 0.0)
            util = sc / alloc_area * 100 if alloc_area > 0 else 0.0
            info(f"{name:<20} {w:>10.2f} {h:>10.2f} {alloc_area:>12.2f} {util:>7.1f}%")
        info("-" * len(hdr))
        info(f"{'Total fabric area':<20} {'':>10} {'':>10} {total_area:>12} {'':>8}")

    @staticmethod
    def _finalise(
        fabric: Fabric,
        final_state: State,
        tile_states: dict[str, State],
    ) -> None:
        """Verify the stitched fabric is complete and log a compact summary.

        Parameters
        ----------
        fabric : Fabric
            The fabric that was stitched.
        final_state : State
            The state returned by the stitching flow.
        tile_states : dict[str, State]
            The recompiled per-tile macro states, keyed by tile name, used to
            report each macro's final size.

        Raises
        ------
        RuntimeError
            If the stitching flow returned without producing a final GDS, i.e.
            the fabric is incomplete despite the flow finishing.
        """
        gds = final_state.get(DesignFormat.GDS)
        if not gds:
            raise RuntimeError(
                "Fabric stitching finished but produced no GDS; the final "
                "fabric is incomplete."
            )

        info("\n=== Fabric summary ===")
        info(f"  Fabric            : {fabric.name}")
        info(f"  Unique tile types : {len(fabric.get_all_unique_tiles())}")
        die_bbox = final_state.metrics.get("design__die__bbox")
        if die_bbox is not None:
            x0, y0, x1, y1 = (float(c) for c in str(die_bbox).split())
            info(f"  Die area          : {x1 - x0:.2f} x {y1 - y0:.2f} um")
        info("  Tile macro sizes:")
        for name in sorted(tile_states):
            tile_bbox = tile_states[name].metrics.get("design__die__bbox")
            if tile_bbox is None:
                continue
            x0, y0, x1, y1 = (float(c) for c in str(tile_bbox).split())
            info(f"    {name:<18} {x1 - x0:>9.2f} x {y1 - y0:>9.2f} um")

    def _validate_project_dir(self, proj_dir: Path, fabric: Fabric) -> None:
        """Validate the project directory structure for required tile directories."""
        info("Validating project directory structure...")
        if not proj_dir.exists():
            raise FileNotFoundError(f"Project directory not found: {proj_dir}")
        if not proj_dir.is_dir():
            raise NotADirectoryError(f"Project path is not a directory: {proj_dir}")

        tile_dir_base: Path = proj_dir / "Tile"
        if not tile_dir_base.exists():
            raise FileNotFoundError(
                f"Tile directory not found: {tile_dir_base}. "
                "Expected structure: <proj_dir>/Tile/<tile_name>/"
            )

        # Validate all tile directories exist
        # Check both regular tiles and SuperTiles from their dictionaries
        missing_tiles: list[str] = []
        found_regular_tiles: int = 0
        found_supertiles: int = 0

        # Build set of all subtile names that are part of SuperTiles
        # Subtiles don't need their own directories
        subtile_names: set[str] = set()
        for supertile in fabric.superTileDic.values():
            for subtile in supertile.tiles:
                subtile_names.add(subtile.name)

        # Validate regular tile directories
        # Skip tiles that are sub-components of SuperTiles
        for tile_name in fabric.tileDic:
            if tile_name in subtile_names:
                # This tile is part of a supertile, skip directory check
                continue
            tile_dir: Path = tile_dir_base / tile_name
            if not tile_dir.exists():
                missing_tiles.append(f"{tile_name} (regular Tile)")
            else:
                found_regular_tiles += 1

        # Validate SuperTile directories
        # Note: Supertiles should have their own directories with compiled output
        for supertile_name in fabric.superTileDic:
            supertile_dir: Path = tile_dir_base / supertile_name
            if not supertile_dir.exists():
                missing_tiles.append(f"{supertile_name} (SuperTile)")
            else:
                found_supertiles += 1

        if missing_tiles:
            raise FileNotFoundError(
                f"Missing tile directories in {tile_dir_base}:\n"
                + "\n".join(f"  - {tile}" for tile in missing_tiles)
            )

        total_types: int = found_regular_tiles + found_supertiles
        if subtile_names:
            info(
                f"✓ Project structure validated: {total_types} tile types found "
                f"({found_regular_tiles} regular tiles, {found_supertiles} supertiles, "
                f"{len(subtile_names)} subtiles within SuperTiles)"
            )
        else:
            info(
                f"✓ Project structure validated: {total_types} tile types found "
                f"({found_regular_tiles} regular tiles, {found_supertiles} supertiles)"
            )

    def _init_compile(self, fabric: Fabric, proj_dir: Path) -> None:
        """Compile all tiles for design space exploration."""
        # optimisation modes to try for each tile
        opt_modes: list[OptMode] = [
            OptMode.BALANCE,
            OptMode.FIND_MIN_HEIGHT,
            OptMode.FIND_MIN_WIDTH,
        ]

        pdk = get_context().pdk
        pdk_root = get_context().pdk_root
        if pdk is None or pdk_root is None:
            raise FlowException(
                "A PDK and PDK root are required to harden tiles; "
                f"got pdk={pdk!r}, pdk_root={pdk_root!r}."
            )
        pdk_root = get_context().installed_pdk_root()

        handlers: list[tuple[Future[WorkerResult], OptMode, Tile | SuperTile]] = []
        with DillProcessPoolExecutor(max_workers=get_context().max_worker) as executor:
            for opt_mode, tile_type in product(
                opt_modes, fabric.get_all_unique_tiles()
            ):
                io_config_path: Path = tile_type.tileDir.parent / "io_pin_order.yaml"
                generate_IO_pin_order_config(tile_type, io_config_path, fabric=fabric)
                base_config_path: Path = (
                    proj_dir / "Tile" / "include" / "gds_config.yaml"
                )
                override_config_path: Path = (
                    tile_type.tileDir.parent / "gds_config.yaml"
                )

                result: Future[WorkerResult] = executor.submit(
                    _run_tile_flow_worker,
                    tile_type,
                    io_config_path,
                    opt_mode,
                    base_config_path,
                    override_config_path,
                    pdk,
                    pdk_root,
                    get_context().models_pack,
                    get_context().proj_lang,
                    FABULOUS_IGNORE_DEFAULT_DIE_AREA=True,
                )
                handlers.append((result, opt_mode, tile_type))

        result_summary: dict[str, dict[str, object]] = {
            opt_mode.value: {} for opt_mode in opt_modes
        }
        for state_future, opt_mode, tile_type in handlers:
            tile_name: str = tile_type.name
            error: str | None = None
            error_trace: str | None = None
            state: State | None = None
            pin_min: dict[str, float] | None = None
            try:
                state, error_trace_worker, pin_min = state_future.result()
                if error_trace_worker:
                    error = "Worker execution failed"
                    error_trace = error_trace_worker
            except Exception as e:  # noqa: BLE001
                error = str(e)
                error_trace = traceback.format_exc()
            # Build metrics dict from state if available
            metrics_dict: dict[str, object] = {}
            if state is not None:
                metric_keys = (
                    "design__die__bbox",
                    "design__core__bbox",
                    "design__instance__area__stdcell",
                    "design__instance__utilization__stdcell",
                    "fabulous__clean_probes",
                )
                metrics_dict = {
                    k: v for k in metric_keys if (v := state.metrics.get(k)) is not None
                }
            if pin_min is not None:
                metrics_dict |= pin_min

            # Add error info if present
            if error is not None:
                metrics_dict["error"] = error
                metrics_dict["error_traceback"] = error_trace

            info(f"opt_mode={opt_mode.value}, tile={tile_name}, metrics={metrics_dict}")
            result_summary[opt_mode.value][tile_name] = metrics_dict

        def custom_serializer(obj: object) -> float | object:
            """Convert Decimal values to float for JSON serialisation."""
            if isinstance(obj, Decimal):
                return float(obj)
            return obj

        if self.run_dir is None:
            raise FlowException("Flow run directory is not set.")
        out_summary_path: Path = Path(self.run_dir) / "tile_optimisation_summary.json"
        out_summary_path.write_text(
            json.dumps(result_summary, indent=4, default=custom_serializer)
        )
        self.config = self.config.copy(TILE_OPT_INFO=str(out_summary_path))

    def run(self, initial_state: State, **_kwargs: dict) -> tuple[State, list[Step]]:
        """Execute the NLP-based fabric flow.

        Flow steps:
        1. Compile all tiles with optimisation mode in parallel
        2. Formulate Non-linear Programming (NLP) problem to minimize total fabric area
        3. Recompile tiles with optimal dimensions in parallel
        4. Stitch all tiles into final fabric

        Parameters
        ----------
        initial_state : State
            Initial state.
        **_kwargs : dict
            Additional keyword arguments.

        Returns
        -------
        tuple[State, list[Step]]
            Final state and list of executed steps.

        Raises
        ------
        RuntimeError
            If tile compilation or NLP optimisation fails.
        FlowException
            When NLP optimisation step fails.
        """
        fabric: Fabric = self.fabric
        proj_dir: Path = Path(self.config["FABULOUS_PROJ_DIR"])
        self.progress_bar.set_max_stage_count(4)

        self._validate_project_dir(proj_dir, fabric)

        # Step 1: Parallel compilation to find minimum dimensions
        info("\n=== Step 1: Finding minimum tile dimensions ===")
        self.progress_bar.start_stage("Finding Minimum Dimensions")
        if self.config.get("TILE_OPT_INFO") is None:
            self._init_compile(fabric, proj_dir)
        else:
            info(
                "Tile optimisation info already present, skipping initial compilation."
            )

        self.progress_bar.start_stage("NLP optimisation")
        info("\n=== Step 2: Solving NLP optimisation ===")
        # Create and run NLP optimisation step
        nlp_config: Config = self.config.copy(FABULOUS_PROJ_DIR=proj_dir)

        nlp_step: FabricAreaOptimisation = FabricAreaOptimisation(
            nlp_config,
            id="SolveNLPoptimisation",
            state_in=initial_state,
            fabric=fabric,
        )
        try:
            nlp_state: State = self.start_step(nlp_step)
        except Exception as e:
            err(f"NLP optimisation step failed to start/execute: {e}")
            err(traceback.format_exc())
            raise FlowException("NLP optimisation step failed") from e

        self.progress_bar.end_stage()

        if self.config.get("FABULOUS_NLP_ONLY"):
            info("\n=== NLP-only mode: skipping recompilation and stitching ===")
            self._log_nlp_summary(nlp_state)
            return nlp_state, []

        # Step 3: Recompile tiles with optimal dimensions
        self.progress_bar.start_stage("Tile Recompilation")
        info("\n=== Step 3: Recompiling tiles with optimal dimensions ===")

        # Step 1 may have been skipped via --tile-opt-info, leaving the config
        # missing or stale; the generator keeps user-edited files.
        for tile_type in fabric.get_all_unique_tiles():
            io_config_path: Path = tile_type.tileDir.parent / "io_pin_order.yaml"
            generate_IO_pin_order_config(tile_type, io_config_path, fabric=fabric)

        # Compile tiles with optimal dimensions in parallel
        pdk = get_context().pdk
        pdk_root = get_context().pdk_root
        if pdk is None or pdk_root is None:
            raise FlowException(
                "A PDK and PDK root are required to harden tiles; "
                f"got pdk={pdk!r}, pdk_root={pdk_root!r}."
            )
        pdk_root = get_context().installed_pdk_root()

        handlers: list[tuple[Future[WorkerResult], Tile | SuperTile]] = []
        with DillProcessPoolExecutor(max_workers=get_context().max_worker) as executor:
            for tile_type in fabric.get_all_unique_tiles():
                io_config_path = tile_type.tileDir.parent / "io_pin_order.yaml"
                base_config_path: Path = (
                    proj_dir / "Tile" / "include" / "gds_config.yaml"
                )
                override_config_path: Path = (
                    tile_type.tileDir.parent / "gds_config.yaml"
                )

                die_area: tuple[int, int, Decimal, Decimal] = nlp_state.metrics[
                    "nlp__tile__area"
                ][tile_type.name]
                optimised_design_dir: Path = (
                    tile_type.tileDir.parent / "macro" / "fabric_optimised"
                )
                # Submit tile compilation with optimal dimensions
                result: Future[WorkerResult] = executor.submit(
                    _run_tile_flow_worker,
                    tile_type,
                    io_config_path,
                    OptMode.NO_OPT,
                    base_config_path,
                    override_config_path,
                    pdk,
                    pdk_root,
                    get_context().models_pack,
                    get_context().proj_lang,
                    design_dir=optimised_design_dir,
                    DIE_AREA=die_area,
                )
                handlers.append((result, tile_type))

        # Collect results
        tile_type_states: dict[str, State] = {}
        for state_future, tile_type in handlers:
            tile_name: str = tile_type.name
            state, error_trace, _ = state_future.result()
            if state is None:
                raise RuntimeError(
                    f"Tile {tile_name} compilation failed:\n{error_trace}"
                )
            if error_trace:
                err(
                    f"Tile {tile_name} had errors but state was recovered:\n"
                    f"{error_trace}"
                )

            # Verify compilation succeeded
            if not state.get(DesignFormat.GDS) or not state.get(DesignFormat.LEF):
                err(f"Tile {tile_name} missing required outputs (GDS or LEF)")
                raise RuntimeError(
                    f"Tile {tile_name} failed final compilation with optimal dimensions"
                )

            tile_type_states[tile_name] = state
            info(f"✓ {tile_name} recompiled successfully")

        info(f"✓ All {len(tile_type_states)} tiles recompiled with optimal dimensions")

        self.progress_bar.end_stage()

        # Step 4: Create final_views symlinks for each tile so the
        # fabric stitching flow can find them at the standard path.
        for tile_name, tile_state in tile_type_states.items():
            gds_output = tile_state.get(DesignFormat.GDS)
            if gds_output is not None and not isinstance(gds_output, LibrelanePath):
                raise RuntimeError(
                    f"Tile {tile_name} has a GDS output of unexpected shape: "
                    f"{gds_output!r}"
                )
            gds_path = Path(str(gds_output)) if gds_output is not None else None
            if gds_path is None:
                raise RuntimeError(
                    f"Tile {tile_name} has no GDS output after recompilation"
                )

            # Walk up from the GDS path to find the run directory containing the
            # `final/` snapshot. Robust to varying step nesting (e.g. write-out
            # steps inside a WhileStep wrapper). librelane's Path is a
            # UserString, so wrap with pathlib.
            final_dir: Path | None = next(
                (
                    parent / "final"
                    for parent in Path(str(gds_path)).parents
                    if (parent / "final").is_dir()
                ),
                None,
            )
            if final_dir is None:
                raise RuntimeError(
                    f"Could not locate final/ directory for tile {tile_name} "
                    f"from GDS path {gds_path}"
                )
            final_views: Path = proj_dir / "Tile" / tile_name / "macro" / "final_views"
            if final_views.is_symlink():
                final_views.unlink()
            elif final_views.is_dir():
                shutil.rmtree(final_views)
            final_views.symlink_to(final_dir)

        info(f"Created final_views symlinks for {len(tile_type_states)} tiles")

        # Step 5: Run fabric stitching
        self.progress_bar.start_stage("Fabric Stitching")

        if get_context().proj_lang == HDLType.VHDL:
            stitching_flow_cls: type[FABulousFabricMacroFlow] = (
                FABulousFabricVHDLMacroFlow
            )
            fabric_ext = "vhdl"
        else:
            stitching_flow_cls = FABulousFabricMacroFlow
            fabric_ext = "v"
        stitching_flow: FABulousFabricMacroFlow = stitching_flow_cls(
            fabric,
            fabric_hdl_paths=[proj_dir / "Fabric" / f"{fabric.name}.{fabric_ext}"],
            tile_macro_dirs={
                k.name: (proj_dir / "Tile" / k.name / "macro" / "final_views")
                for k in fabric.get_all_unique_tiles()
            },
            base_config_path=proj_dir / "Fabric" / "gds_config.yaml",
            design_dir=proj_dir / "Fabric" / "macro",
            pdk=get_context().pdk,
            pdk_root=get_context().installed_pdk_root(),
        )

        final_state: State = stitching_flow.start()
        self.progress_bar.end_stage()

        # Confirm the stitch actually produced a fabric before declaring success.
        self._finalise(fabric, final_state, tile_type_states)
        info("\nFabric flow completed successfully!")
        return final_state, []
