"""Test module for FABulous CLI command functionality.

This module contains tests for various CLI commands including fabric generation, tile
generation, bitstream creation, simulation execution, and GUI commands.
"""

import os
import shutil
import subprocess
import sys
import tkinter as tk
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from librelane.state.state import State
from pytest_mock import MockerFixture

from fabulous.custom_exception import CommandError, EnvironmentNotSet
from fabulous.fabric_definition.configmem import empty_config_mem
from fabulous.fabric_definition.define import ConfigBitMode, HDLType
from fabulous.fabric_definition.switch_matrix import SwitchMatrix
from fabulous.fabric_generator.gds_generator.steps.tile_area_opt import OptMode
from fabulous.fabric_generator.parser.parse_switchmatrix import parseList
from fabulous.fabulous import main
from fabulous.fabulous_repl.cmd_macro import _resolve_directional_fix
from fabulous.fabulous_repl.command_set_base import META_DATA_DIR
from fabulous.fabulous_repl.fabulous_repl import FABulousREPL
from fabulous.fabulous_repl.helper import create_project, setup_logger
from fabulous.fabulous_settings import get_context, init_context, reset_context
from tests.conftest import (
    normalize_and_check_for_errors,
    run_cmd,
    use_core_only_plugins,
)
from tests.fabric_gen_test.test_fabric_automation import MULADD_SRC, MULADD_VHDL_SRC
from tests.repl_test.conftest import MOCK_COMPLETED_PROCESS, TILE, find_task_calls

SIM_CMD = "run_simulation fst ./user_design/sequential_16bit_en.bin"


def test_load_fabric(cli: FABulousREPL, caplog: pytest.LogCaptureFixture) -> None:
    """Test loading fabric from CSV file."""

    run_cmd(cli, "load_fabric")
    log = normalize_and_check_for_errors(caplog.text)
    assert "Loading fabric" in log[0]
    assert "Complete" in log[-1]


def test_load_fabric_tile_without_tile_folder_fails(
    cli: FABulousREPL, caplog: pytest.LogCaptureFixture
) -> None:
    """A fabric tile with no `Tile/<name>/` folder fails `load_fabric`."""
    project_dir = cli.projectDir
    (project_dir / "Other").mkdir()
    (project_dir / "Tile" / "W_IO").rename(project_dir / "Other" / "W_IO")
    fabric_csv = project_dir / "fabric.csv"
    fabric_csv.write_text(
        fabric_csv.read_text().replace("./Tile/W_IO/", "./Other/W_IO/")
    )

    run_cmd(cli, "load_fabric")

    assert cli.exit_code != 0
    assert "Tile W_IO is in the fabric but has no Tile/W_IO/ folder" in caplog.text


@pytest.mark.parametrize(
    ("argv", "use_cwd"),
    [
        pytest.param(["FABulous", "run", "load_fabric"], True, id="inside-project"),
        pytest.param(
            ["FABulous", "-p", "{project}", "run", "load_fabric"],
            False,
            id="outside-project",
        ),
    ],
)
def test_run_loads_fabric_from_any_directory(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    argv: list[str],
    use_cwd: bool,
) -> None:
    """The project's `yosys/` folder must not replace the Yosys tool.

    A warm `cache_yosys_synthesis` never executes the tool, so the resolved path is
    checked as well as the exit code.
    """
    if use_cwd:
        monkeypatch.chdir(project)
    monkeypatch.setattr(
        sys, "argv", [arg.replace("{project}", str(project)) for arg in argv]
    )

    with pytest.raises(SystemExit) as exc_info:
        main()

    assert exc_info.value.code == 0
    assert get_context().yosys_path != project / "yosys"
    log = capsys.readouterr().out
    assert "Complete" in log
    assert "ERROR" not in log


def test_gen_config_mem(cli: FABulousREPL, caplog: pytest.LogCaptureFixture) -> None:
    """Test generating configuration memory."""
    run_cmd(cli, f"gen_config_mem {TILE}")
    log = normalize_and_check_for_errors(caplog.text)
    assert f"Generating Config Memory for {TILE}" in log[0]
    assert "ConfigMem generation complete" in log[-1]


def test_gen_config_mem_for_a_supertile(
    cli: FABulousREPL, mocker: MockerFixture
) -> None:
    """A supertile's bits sit in its master's free crosspoints, so it has a memory."""
    generate = mocker.patch.object(cli.fabulousAPI, "gen_super_tile_config_mem")

    run_cmd(cli, "gen_config_mem DSP")

    generate.assert_called_once_with("DSP")


def test_gen_switch_matrix(cli: FABulousREPL, caplog: pytest.LogCaptureFixture) -> None:
    """Test generating switch matrix."""
    run_cmd(cli, f"gen_switch_matrix {TILE}")
    log = normalize_and_check_for_errors(caplog.text)
    assert f"Generating switch matrix for {TILE}" in log[0]
    assert "Switch matrix generation complete" in log[-1]


def test_switch_matrix_list_csv_conversion_preserve_order(
    cli: FABulousREPL, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """With --preserve-list-order the .list -> .csv -> .list round trip is exact.

    The intermediate CSV encodes each mux-input position, so a preserve read
    recovers the exact per-mux ordering (the bitstream depends on it) even
    though the regenerated .list text may differ from the original.
    """
    src = cli.projectDir / f"Tile/{TILE}/{TILE}_switch_matrix.list"
    csv = tmp_path / "sm.csv"
    run_cmd(cli, f"list_to_csv --preserve-list-order {src} {csv}")
    assert csv.exists()

    back = tmp_path / "sm.list"
    run_cmd(cli, f"csv_to_list --preserve-list-order {csv} {back}")
    assert back.exists()
    normalize_and_check_for_errors(caplog.text)

    # The logical switch-matrix ordering must survive the round trip.
    assert parseList(back, "source") == parseList(src, "source")


def test_switch_matrix_list_csv_conversion_default(
    cli: FABulousREPL, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Without the flag, the conversion still preserves connectivity (not order)."""
    src = cli.projectDir / f"Tile/{TILE}/{TILE}_switch_matrix.list"
    csv = tmp_path / "sm.csv"
    run_cmd(cli, f"list_to_csv {src} {csv}")
    back = tmp_path / "sm.list"
    run_cmd(cli, f"csv_to_list {csv} {back}")
    normalize_and_check_for_errors(caplog.text)

    # Same muxes and the same set of inputs per mux; only the order may differ.
    src_conns = parseList(src, "source")
    back_conns = parseList(back, "source")
    assert src_conns.keys() == back_conns.keys()
    assert all(set(back_conns[k]) == set(src_conns[k]) for k in src_conns)


def test_gen_tile(cli: FABulousREPL, caplog: pytest.LogCaptureFixture) -> None:
    """Test generating tile."""
    run_cmd(cli, f"gen_tile {TILE}")
    log = normalize_and_check_for_errors(caplog.text)
    assert f"Generating tile {TILE}" in log[0]
    assert "Tile generation complete" in log[-1]


def test_gen_all_tile(cli: FABulousREPL, caplog: pytest.LogCaptureFixture) -> None:
    """Test generating all tiles."""
    run_cmd(cli, "gen_all_tile")
    log = normalize_and_check_for_errors(caplog.text)
    assert "Generating all tiles" in log[0]
    assert "All tiles generation complete" in log[-1]


def test_gen_tile_aborts_on_sub_command_failure(
    cli: FABulousREPL, mocker: MockerFixture
) -> None:
    """A failing sub-command aborts gen_tile instead of being silently skipped.

    gen_tile dispatches gen_switch_matrix / gen_config_mem through
    onecmd_plus_hooks, which swallows exceptions and only records them in
    exit_code. The exit-code guard must turn that sub-command failure into a
    gen_tile failure so the following step is not silently skipped (AGENTS.md:
    surface failures, no fallbacks).
    """
    mocker.patch.object(
        cli.fabulousAPI, "genSwitchMatrix", side_effect=RuntimeError("boom")
    )
    gen_config_mem = mocker.patch(
        "fabulous.fabulous_repl.cmd_fabric_gen.generate_tile_config_mem"
    )

    run_cmd(cli, f"gen_tile {TILE}")

    assert cli.exit_code != 0, "gen_tile must report the failed sub-command"
    gen_config_mem.assert_not_called()


@pytest.fixture
def chain_cli(cli: FABulousREPL) -> FABulousREPL:
    """A REPL on a FLIPFLOP_CHAIN fabric, with the empty memories the parser gives."""
    cli.fabulousAPI.fabric.configBitMode = ConfigBitMode.FLIPFLOP_CHAIN
    for tile in cli.fabulousAPI.fabric.tileDic.values():
        tile.config_mem = empty_config_mem(tile.config_mem.source)
    for super_tile in cli.fabulousAPI.fabric.superTileDic.values():
        super_tile.config_mem = empty_config_mem(super_tile.config_mem.source)
    return cli


def test_a_chain_fabric_has_no_config_mem_to_generate(
    chain_cli: FABulousREPL, caplog: pytest.LogCaptureFixture
) -> None:
    """Asked for a mapping a chain fabric does not have, the command says so."""
    run_cmd(chain_cli, f"gen_config_mem {TILE}")

    assert "no configuration memory to generate" in caplog.text


@pytest.mark.parametrize("tile", [TILE, "DSP"])
def test_a_chain_fabric_generates_a_tile_without_a_mapping(
    chain_cli: FABulousREPL, mocker: MockerFixture, tile: str
) -> None:
    """`gen_tile` on a chain fabric skips the configuration memory."""
    generate = mocker.patch(
        "fabulous.fabulous_repl.cmd_fabric_gen.generate_tile_config_mem"
    )
    super_tile = mocker.patch.object(chain_cli.fabulousAPI, "gen_super_tile_config_mem")

    run_cmd(chain_cli, f"gen_tile {tile}")

    assert chain_cli.exit_code == 0
    generate.assert_not_called()
    super_tile.assert_not_called()


def test_a_supertile_with_no_bits_of_its_own_needs_no_master_mapping(
    chain_cli: FABulousREPL,
) -> None:
    """A supertile with no bits of its own does not read its master's mapping."""
    super_tile = chain_cli.fabulousAPI.fabric.superTileDic["DSP"]
    memory = super_tile.config_mem

    chain_cli.fabulousAPI.gen_super_tile_config_mem("DSP")

    assert super_tile.config_mem is memory


def test_an_unused_supertile_still_finds_its_master(cli: FABulousREPL) -> None:
    """An unused supertile's master is found among the unused tiles."""
    fabric = cli.fabulousAPI.fabric
    super_tile = fabric.superTileDic.pop("DSP")
    fabric.unusedSuperTileDic["DSP"] = super_tile
    for child in super_tile.tiles:
        fabric.unusedTileDic[child.name] = fabric.tileDic.pop(child.name)
    super_tile.switch_matrix = SwitchMatrix(
        matrix_file=super_tile.directory / "DSP_switch_matrix.list",
        connections={},
        hdl_config_bits=4,
    )

    # Reaching the mapping check at all is the point; the master is ungenerated.
    with pytest.raises(ValueError, match="Generate its mapping before"):
        cli.fabulousAPI.gen_super_tile_config_mem("DSP")


def test_a_supertile_will_not_borrow_from_an_ungenerated_master(
    cli: FABulousREPL,
) -> None:
    """A supertile mapping is refused until its master's mapping exists."""
    super_tile = cli.fabulousAPI.fabric.superTileDic["DSP"]
    # The demo supertile has no bits of its own.
    super_tile.switch_matrix = SwitchMatrix(
        matrix_file=super_tile.directory / "DSP_switch_matrix.list",
        connections={},
        hdl_config_bits=4,
    )

    with pytest.raises(ValueError, match="Generate its mapping before"):
        cli.fabulousAPI.gen_super_tile_config_mem("DSP")


def test_a_tile_generates_into_its_own_directory(cli: FABulousREPL) -> None:
    """A tile outside `Tile/<name>` generates all its files into its own directory."""
    tile = cli.fabulousAPI.fabric.tileDic[TILE]
    elsewhere = cli.projectDir / "elsewhere"
    elsewhere.mkdir()
    tile.tileDir = elsewhere / f"{TILE}.csv"

    run_cmd(cli, f"gen_tile {TILE}")

    for name in (f"{TILE}_switch_matrix", f"{TILE}_ConfigMem", TILE):
        assert (elsewhere / f"{name}.{cli.extension}").is_file()


def test_a_stray_directory_does_not_make_a_tile_a_supertile(
    cli: FABulousREPL,
) -> None:
    """A stray subdirectory does not make a tile a supertile."""
    (cli.projectDir / "Tile" / TILE / "stray").mkdir()

    run_cmd(cli, f"gen_tile {TILE}")

    assert cli.exit_code == 0
    assert (cli.projectDir / "Tile" / TILE / f"{TILE}.{cli.extension}").is_file()


def test_gen_fabric(cli: FABulousREPL, caplog: pytest.LogCaptureFixture) -> None:
    """Test generating fabric."""
    run_cmd(cli, "gen_fabric")
    log = normalize_and_check_for_errors(caplog.text)
    assert "Generating fabric " in log[0]
    assert "Fabric generation complete" in log[-1]


def test_gen_geometry(cli: FABulousREPL, caplog: pytest.LogCaptureFixture) -> None:
    """Test generating geometry."""
    # Test with default padding
    run_cmd(cli, "gen_geometry")
    log = normalize_and_check_for_errors(caplog.text)
    assert "Generating geometry" in log[0]
    assert "geometry generation complete" in log[-2].lower()

    # Test with custom padding
    run_cmd(cli, "gen_geometry 16")
    log = normalize_and_check_for_errors(caplog.text)
    assert "Generating geometry" in log[0]
    assert "can now be imported into fabulator" in log[-1].lower()


def test_gen_top_wrapper(cli: FABulousREPL, caplog: pytest.LogCaptureFixture) -> None:
    """Test generating top wrapper."""
    run_cmd(cli, "gen_top_wrapper")
    log = normalize_and_check_for_errors(caplog.text)
    assert "Generating top wrapper" in log[0]
    assert "Top wrapper generation complete" in log[-1]


def test_run_fab(cli: FABulousREPL, caplog: pytest.LogCaptureFixture) -> None:
    """Test running FABulous fabric flow."""
    run_cmd(cli, "run_fab")
    log = normalize_and_check_for_errors(caplog.text)
    assert "Running FABulous" in log[0]
    assert "FABulous fabric flow complete" in log[-1]


def test_run_FABulous_fabric_deprecated(
    cli: FABulousREPL, caplog: pytest.LogCaptureFixture
) -> None:
    """Test the deprecated `run_FABulous_fabric` alias delegates to `run_fab`."""
    run_cmd(cli, "run_FABulous_fabric")

    assert any("deprecated" in r.message.lower() for r in caplog.records)
    assert any("run_fab" in r.message for r in caplog.records)
    log = normalize_and_check_for_errors(caplog.text)
    assert "FABulous fabric flow complete" in log[-1]


def test_gen_routing_model(cli: FABulousREPL, caplog: pytest.LogCaptureFixture) -> None:
    """Test generating the routing model."""
    run_cmd(cli, "gen_routing_model")
    log = normalize_and_check_for_errors(caplog.text)
    assert "Generating routing model" in log[0]
    assert "Generated routing model" in log[-1]

    meta_data_dir = cli.projectDir / META_DATA_DIR
    for name in (
        "pips.txt",
        "bel.txt",
        "bel.v2.txt",
        "bel.v3.txt",
        "template.pcf",
        "placement_estimate.txt",
    ):
        assert (meta_data_dir / name).exists()


def test_gen_model_npnr_is_deprecated_alias(
    cli: FABulousREPL, caplog: pytest.LogCaptureFixture
) -> None:
    """The deprecated `gen_model_npnr` name still runs `gen_routing_model`."""
    run_cmd(cli, "gen_model_npnr")

    assert cli.exit_code == 0
    assert "'gen_model_npnr' command is deprecated" in caplog.text
    assert (cli.projectDir / META_DATA_DIR / "pips.txt").exists()


def test_gen_routing_model_unknown_backend(
    cli: FABulousREPL, caplog: pytest.LogCaptureFixture
) -> None:
    """An unregistered backend fails loudly and names what is available."""
    run_cmd(cli, "gen_routing_model --backend does_not_exist")
    assert cli.exit_code != 0
    assert "No place-and-route model registered for 'does_not_exist'" in caplog.text
    assert "nextpnr" in caplog.text


def test_gen_io_pin_config(cli: FABulousREPL, caplog: pytest.LogCaptureFixture) -> None:
    """Test generating an IO pin configuration YAML file for a tile."""
    output_file = cli.projectDir / "Tile" / TILE / "io_pin_order.yaml"

    assert not output_file.exists()

    run_cmd(cli, f"gen_io_pin_config {TILE}")
    log = normalize_and_check_for_errors(caplog.text)

    assert f"Generating IO pin config for {TILE}" in log[0]
    assert "IO pin config generation complete" in log[-1]
    assert output_file.exists()


def test_gen_all_io_pin_config(
    cli: FABulousREPL, caplog: pytest.LogCaptureFixture
) -> None:
    """Test generating the IO pin configuration YAML for every tile."""
    tiles = cli.fabulousAPI.fabric.get_all_unique_tiles()
    output_files = [tile.tileDir.parent / "io_pin_order.yaml" for tile in tiles]
    assert not any(f.exists() for f in output_files)

    run_cmd(cli, "gen_all_io_pin_config")
    log = normalize_and_check_for_errors(caplog.text)

    assert "IO pin config generation complete" in log[-1]
    assert all(f.exists() for f in output_files)


def test_gen_macro_tile_with_io_pin_config_skips_generation(
    cli: FABulousREPL, mocker: MockerFixture, tmp_path: Path
) -> None:
    """`gen_macro tile --io-pin-config <file>` uses the user-provided pin config."""
    mocker.patch(
        "fabulous.fabulous_repl.cmd_macro.require_pdk_config",
        return_value=("sky130A", Path("/pdk")),
    )
    gen_pin_order_spy = mocker.spy(cli.fabulousAPI, "gen_io_pin_order_config")
    gen_tile_macro_mock = mocker.patch.object(cli.fabulousAPI, "genTileMacro")

    user_pin_config = tmp_path / "custom_pin_config.yaml"
    user_pin_config.touch()

    run_cmd(cli, f"gen_macro tile {TILE} --io-pin-config {user_pin_config}")

    gen_pin_order_spy.assert_not_called()
    gen_tile_macro_mock.assert_called_once()
    assert gen_tile_macro_mock.call_args.args[1] == user_pin_config.resolve()


def test_gen_macro_tile_without_io_pin_config_generates_for_tile(
    cli: FABulousREPL, mocker: MockerFixture
) -> None:
    """Without ``--io-pin-config``, the CLI auto-generates the pin order for a tile."""
    mocker.patch(
        "fabulous.fabulous_repl.cmd_macro.require_pdk_config",
        return_value=("sky130A", Path("/pdk")),
    )
    gen_pin_order_mock = mocker.patch.object(cli.fabulousAPI, "gen_io_pin_order_config")
    gen_tile_macro_mock = mocker.patch.object(cli.fabulousAPI, "genTileMacro")

    run_cmd(cli, f"gen_macro tile {TILE}")

    expected_pin_order = cli.projectDir / "Tile" / TILE / "io_pin_order.yaml"
    gen_pin_order_mock.assert_called_once()
    assert gen_pin_order_mock.call_args.args[1] == expected_pin_order
    assert gen_tile_macro_mock.call_args.args[1] == expected_pin_order


def test_run_FABulous_bitstream_deprecated(
    cli: FABulousREPL, caplog: pytest.LogCaptureFixture, mocker: MockerFixture
) -> None:
    """Test the deprecated `run_FABulous_bitstream` delegates to compile_design."""
    mocker.patch("subprocess.run", return_value=MOCK_COMPLETED_PROCESS)
    run_cmd(cli, "run_fab")

    run_cmd(cli, "run_FABulous_bitstream ./user_design/sequential_16bit_en.v")

    assert any("deprecated" in r.message.lower() for r in caplog.records)
    assert any("compile_design" in r.message for r in caplog.records)


@pytest.mark.usefixtures("simulation_mock")
def test_run_simulation(
    cli: FABulousREPL,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test running simulation via Taskfile."""
    run_cmd(cli, SIM_CMD)
    log = normalize_and_check_for_errors(caplog.text)
    assert "Simulation finished" in log[-1]


@pytest.mark.usefixtures("simulation_mock")
def test_run_simulation_makefile_fallback(
    cli: FABulousREPL,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test simulation falls back to Makefile with deprecation warning."""
    # Remove Taskfile.yml so it falls back to Makefile
    (cli.projectDir / "Test" / "Taskfile.yml").unlink()

    caplog.clear()
    run_cmd(cli, SIM_CMD)

    assert any("deprecated" in r.message.lower() for r in caplog.records)
    assert any("Simulation finished" in r.message for r in caplog.records)


@pytest.mark.usefixtures("simulation_mock")
def test_run_simulation_no_taskfile_no_makefile(
    cli: FABulousREPL,
) -> None:
    """Test simulation errors when neither Taskfile.yml nor Makefile exists."""
    # Remove both Taskfile.yml and Makefile
    test_dir = cli.projectDir / "Test"
    (test_dir / "Taskfile.yml").unlink()
    (test_dir / "Makefile").unlink(missing_ok=True)

    run_cmd(cli, SIM_CMD)
    assert cli.exit_code != 0


@pytest.mark.usefixtures("simulation_mock")
def test_run_simulation_with_extra_flags(
    cli: FABulousREPL,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test simulation passes extra iverilog flags to Taskfile."""
    run_cmd(cli, f'{SIM_CMD} --extra-iverilog-flag="-DSOME_DEFINE"')
    log = normalize_and_check_for_errors(caplog.text)
    assert "Simulation finished" in log[-1]

    task_cmds = find_task_calls()
    assert len(task_cmds) >= 1
    assert any("EXTRA_IVERILOG_FLAGS" in arg for arg in task_cmds[-1])


@pytest.mark.usefixtures("simulation_mock")
def test_run_simulation_with_extra_nvc_flag(
    cli: FABulousREPL,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test simulation passes --extra-nvc-flag to Taskfile as EXTRA_NVC_FLAGS."""
    run_cmd(cli, f'{SIM_CMD} --extra-nvc-flag="--ieee-warnings=error"')
    log = normalize_and_check_for_errors(caplog.text)
    assert "Simulation finished" in log[-1]

    task_cmds = find_task_calls()
    assert len(task_cmds) >= 1
    assert any("EXTRA_NVC_FLAGS" in arg for arg in task_cmds[-1])


@pytest.mark.usefixtures("simulation_mock")
def test_run_simulation_with_simulator_flag(
    cli: FABulousREPL,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test simulation passes --simulator to Taskfile as SIMULATOR."""
    for sim in ("iverilog", "xvlog", "nvc", "ghdl", "xvhdl", "auto"):
        run_cmd(cli, f"{SIM_CMD} --simulator={sim}")
        log = normalize_and_check_for_errors(caplog.text)
        assert "Simulation finished" in log[-1]

        task_cmds = find_task_calls()
        assert len(task_cmds) >= 1
        assert any(f"SIMULATOR={sim}" in arg for arg in task_cmds[-1])


@pytest.mark.usefixtures("simulation_mock")
def test_run_simulation_with_design_flag(
    cli: FABulousREPL,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test simulation passes --design flag to Taskfile as DESIGN variable."""
    run_cmd(cli, f"{SIM_CMD} -d my_custom_design")
    log = normalize_and_check_for_errors(caplog.text)
    assert "Simulation finished" in log[-1]

    task_cmds = find_task_calls()
    assert len(task_cmds) >= 1
    assert any("DESIGN=my_custom_design" in arg for arg in task_cmds[-1])


def test_run_tcl_with_tcl_command(
    cli: FABulousREPL, caplog: pytest.LogCaptureFixture, tmp_path: Path
) -> None:
    """Test running a Tcl script with tcl command."""
    script_content = '# Dummy Tcl script\nputs "Text from tcl"'
    tcl_script_path = tmp_path / "test_script.tcl"
    with tcl_script_path.open("w") as f:
        f.write(script_content)

    run_cmd(cli, f"run_tcl {str(tcl_script_path)}")
    log = normalize_and_check_for_errors(caplog.text)
    assert f"Execute TCL script {str(tcl_script_path)}" in log[0]
    assert "TCL script executed" in log[-1]


def test_run_tcl_with_fabulous_command(
    cli: FABulousREPL, caplog: pytest.LogCaptureFixture, tmp_path: Path
) -> None:
    """Test running a Tcl script with FABulous command."""
    test_script = tmp_path / "test_script.tcl"
    test_script.write_text(
        "load_fabric\n"
        "gen_user_design_wrapper user_design/sequential_16bit_en.v "
        "user_design/top_wrapper.v\n"
    )
    run_cmd(cli, f"run_tcl {test_script}")
    log = normalize_and_check_for_errors(caplog.text)
    assert "Generated user design top wrapper" in log[-2]
    assert "TCL script executed" in log[-1]


def test_run_fab_sv_extension(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test running FABulous fabric flow with .sv (SystemVerilog) extension files.

    This test verifies that .sv files are correctly handled as Verilog files throughout
    the fabric generation process, using the same code path as run_fab but
    with BEL files using .sv extension.
    """
    monkeypatch.setenv("FAB_PROJ_DIR", str(project))

    # Convert .v BEL files to .sv
    for v_file in project.rglob("*.v"):
        if "models_pack" not in v_file.name:
            sv_file = v_file.with_suffix(".sv")
            v_file.rename(sv_file)

    # Update CSV files to reference .sv instead of .v
    for csv_file in project.rglob("*.csv"):
        content = csv_file.read_text()
        content = content.replace(".v,", ".sv,")
        content = content.replace(".v\n", ".sv\n")
        csv_file.write_text(content)

    init_context(project)
    use_core_only_plugins(monkeypatch)
    cli = FABulousREPL(
        "verilog",
        force=False,
        interactive=False,
        verbose=False,
        debug=True,
    )
    cli.debug = True
    run_cmd(cli, "load_fabric")

    # Clear caplog before running fabric flow to get clean assertions
    caplog.clear()

    # Run the fabric flow with .sv files
    run_cmd(cli, "run_fab")
    log = normalize_and_check_for_errors(caplog.text)
    assert "Running FABulous" in log[0]
    assert "FABulous fabric flow complete" in log[-1]


def test_exit_code_reset_after_error(cli: FABulousREPL) -> None:
    """Test that exit code is reset between commands (regression test for issue #574).

    After a command fails, subsequent successful commands should not be affected by the
    stale exit code from the previous failure.
    """
    # Run a command that fails (invalid tile name)
    run_cmd(cli, "gen_config_mem INVALID_TILE_NAME")
    assert cli.exit_code != 0, "First command should fail"

    # Run a command that succeeds
    run_cmd(cli, "load_fabric")

    assert cli.exit_code == 0, "Exit code should be reset after successful command"


@pytest.mark.parametrize("installed", [True, False])
def test_start_fabulator_without_load_fabric(
    fabulous_project: Path,
    monkeypatch: pytest.MonkeyPatch,
    mocker: MockerFixture,
    caplog: pytest.LogCaptureFixture,
    installed: bool,
) -> None:
    """start_FABulator works before any other command and fails with a hint."""
    init_context(fabulous_project)
    use_core_only_plugins(monkeypatch)
    cli = FABulousREPL("verilog", interactive=False)
    if installed:
        (fabulous_project / "pom.xml").touch()
    get_context().fabulator_root = fabulous_project if installed else None
    mocker.patch("fabulous.fabulous_repl.cmd_gui.shutil.which", return_value="mvn")
    popen = mocker.patch("fabulous.fabulous_repl.cmd_gui.sp.Popen")

    run_cmd(cli, "start_FABulator")

    assert popen.called == installed
    assert (cli.exit_code == 0) == installed
    assert ("install_FABulator" in caplog.text) != installed


@pytest.mark.parametrize(
    ("pdk", "family", "lyp", "auto_resolve_pdk_root"),
    [
        pytest.param(
            "ihp-sg13g2",
            "ihp-sg13",
            "sg13g2.lyp",
            True,
            id="ihp_sg13g2_fresh_ciel_install",
        ),
        pytest.param(
            "ihp-sg13cmos5l",
            "ihp-sg13",
            "sg13cmos5l.lyp",
            True,
            id="ihp_sg13cmos5l_fresh_ciel_install",
        ),
        pytest.param(
            "sky130A",
            "sky130",
            "sky130A.lyp",
            False,
            id="sky130A_explicit_pdk_root",
        ),
        pytest.param(
            "gf180mcuD",
            "gf180mcu",
            "gf180mcu.lyp",
            True,
            id="gf180mcuD_fresh_ciel_install",
        ),
        pytest.param(
            "gf180mcuD",
            "gf180mcu",
            "gf180mcu.lyp",
            False,
            id="gf180mcuD_explicit_pdk_root",
        ),
    ],
)
def test_start_klayout_gui_layer_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mocker: MockerFixture,
    pdk: str,
    family: str,
    lyp: str,
    auto_resolve_pdk_root: bool,
) -> None:
    """The layer file resolves to ``pdk_root/<pdk>/libs.tech/klayout/tech/<lyp>``.

    Covers both branches: ciel auto-resolution of `pdk_root` (fresh install)
    and an explicit `FAB_PDK_ROOT`
    """
    reset_context()
    for key in list(os.environ.keys()):
        if key.startswith("FAB_"):
            monkeypatch.delenv(key, raising=False)

    # tests/conftest.py patches get_ciel_home() to ``tmp_path/.ciel``.
    pdk_root = tmp_path / ".ciel" / family
    expected_layer_file = pdk_root / pdk / "libs.tech" / "klayout" / "tech" / lyp
    expected_layer_file.parent.mkdir(parents=True, exist_ok=True)
    expected_layer_file.touch()

    monkeypatch.setenv("FAB_PDK", pdk)
    if not auto_resolve_pdk_root:
        monkeypatch.setenv("FAB_PDK_ROOT", str(pdk_root))

    gds_file = tmp_path / "fabric.gds"
    gds_file.touch()
    run_mock = mocker.patch("subprocess.run", return_value=MOCK_COMPLETED_PROCESS)

    project_dir = tmp_path / "proj"
    create_project(project_dir)
    init_context(project_dir)
    setup_logger(0, False)
    use_core_only_plugins(monkeypatch)
    cli = FABulousREPL(
        "verilog", force=False, interactive=False, verbose=False, debug=True
    )
    run_cmd(cli, f"start_klayout_gui {gds_file}")

    cmd: list[str] = run_mock.call_args.args[0]
    assert "-l" in cmd, f"klayout invocation missing -l: {cmd}"
    assert Path(cmd[cmd.index("-l") + 1]) == expected_layer_file


def test_start_klayout_gui_missing_layer_file_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mocker: MockerFixture,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A missing `<pdk>.lyp` fails the command before KLayout starts."""
    reset_context()
    for key in list(os.environ.keys()):
        if key.startswith("FAB_"):
            monkeypatch.delenv(key, raising=False)
    pdk_root = tmp_path / "custom_pdk"
    pdk_root.mkdir()
    monkeypatch.setenv("FAB_PDK", "custom")
    monkeypatch.setenv("FAB_PDK_ROOT", str(pdk_root))
    gds_file = tmp_path / "fabric.gds"
    gds_file.touch()
    run_mock = mocker.patch("subprocess.run", return_value=MOCK_COMPLETED_PROCESS)

    project_dir = tmp_path / "proj"
    create_project(project_dir)
    init_context(project_dir)
    setup_logger(0, False)
    use_core_only_plugins(monkeypatch)
    cli = FABulousREPL(
        "verilog", force=False, interactive=False, verbose=False, debug=True
    )
    run_cmd(cli, f"start_klayout_gui {gds_file}")

    assert cli.exit_code != 0
    captured = capfd.readouterr()
    assert "KLayout layer file" in captured.out + captured.err
    run_mock.assert_not_called()


class TestResolveDirectionalFix:
    """``_resolve_directional_fix`` maps a fix flag onto a directional mode."""

    def test_fix_height_implies_find_min_width(self) -> None:
        mode, die_area = _resolve_directional_fix(OptMode.NO_OPT, None, Decimal(245))
        assert mode == OptMode.FIND_MIN_WIDTH
        assert die_area == [0, 0, Decimal(245), Decimal(245)]

    def test_fix_width_implies_find_min_height(self) -> None:
        mode, die_area = _resolve_directional_fix(OptMode.NO_OPT, Decimal(246), None)
        assert mode == OptMode.FIND_MIN_HEIGHT
        assert die_area == [0, 0, Decimal(246), Decimal(246)]

    def test_fix_height_consistent_with_explicit_mode(self) -> None:
        mode, _ = _resolve_directional_fix(OptMode.FIND_MIN_WIDTH, None, Decimal(245))
        assert mode == OptMode.FIND_MIN_WIDTH

    def test_fix_height_conflicts_with_find_min_height(self) -> None:
        with pytest.raises(
            ValueError, match="only valid with --optimise find_min_width"
        ):
            _resolve_directional_fix(OptMode.FIND_MIN_HEIGHT, None, Decimal(245))

    def test_fix_width_conflicts_with_balance(self) -> None:
        with pytest.raises(
            ValueError, match="only valid with --optimise find_min_height"
        ):
            _resolve_directional_fix(OptMode.BALANCE, Decimal(246), None)

    def test_both_fix_flags_raise(self) -> None:
        with pytest.raises(ValueError, match="only one of"):
            _resolve_directional_fix(OptMode.NO_OPT, Decimal(246), Decimal(245))

    def test_no_fix_flags_passthrough(self) -> None:
        mode, die_area = _resolve_directional_fix(OptMode.BALANCE, None, None)
        assert mode == OptMode.BALANCE
        assert die_area is None


class TestGenMacroTileFlags:
    """End-to-end CLI wiring for the explicit size flags."""

    def _patch(self, cli: FABulousREPL, mocker: MockerFixture) -> MagicMock:
        mocker.patch(
            "fabulous.fabulous_repl.cmd_macro.require_pdk_config",
            return_value=("sky130A", Path("/pdk")),
        )
        mocker.patch.object(cli.fabulousAPI, "gen_io_pin_order_config")
        return mocker.patch.object(cli.fabulousAPI, "genTileMacro")

    def test_fix_height_sets_mode_and_die_area(
        self, cli: FABulousREPL, mocker: MockerFixture
    ) -> None:
        gen_macro = self._patch(cli, mocker)

        run_cmd(cli, f"gen_macro tile {TILE} --fix-height 245")

        kwargs = gen_macro.call_args.kwargs
        assert kwargs["optimisation"] == OptMode.FIND_MIN_WIDTH
        overrides = kwargs["custom_config_overrides"]
        assert overrides["DIE_AREA"] == [0, 0, Decimal(245), Decimal(245)]
        assert overrides["FABULOUS_OPT_MODE"] == OptMode.FIND_MIN_WIDTH

    def test_fix_width_sets_mode_and_die_area(
        self, cli: FABulousREPL, mocker: MockerFixture
    ) -> None:
        gen_macro = self._patch(cli, mocker)

        run_cmd(cli, f"gen_macro tile {TILE} --fix-width 246")

        kwargs = gen_macro.call_args.kwargs
        assert kwargs["optimisation"] == OptMode.FIND_MIN_HEIGHT
        assert kwargs["custom_config_overrides"]["DIE_AREA"] == [
            0,
            0,
            Decimal(246),
            Decimal(246),
        ]

    def test_fix_height_conflicting_mode_aborts(
        self, cli: FABulousREPL, mocker: MockerFixture, caplog: pytest.LogCaptureFixture
    ) -> None:
        gen_macro = self._patch(cli, mocker)

        run_cmd(
            cli,
            f"gen_macro tile {TILE} --optimise find_min_height --fix-height 245",
        )

        gen_macro.assert_not_called()
        assert "only valid with --optimise find_min_width" in caplog.text

    def test_override_merges_custom_yaml(
        self, cli: FABulousREPL, mocker: MockerFixture, tmp_path: Path
    ) -> None:
        gen_macro = self._patch(cli, mocker)
        override = tmp_path / "ov.yaml"
        override.write_text("DIODE_ON_PORTS: both\n")

        run_cmd(cli, f"gen_macro tile {TILE} --override {override}")

        assert (
            gen_macro.call_args.kwargs["custom_config_overrides"]["DIODE_ON_PORTS"]
            == "both"
        )


class TestGenMacroFullForwarding:
    """End-to-end CLI wiring: flags forwarded to the API entrypoint."""

    def _patch(self, cli: FABulousREPL, mocker: MockerFixture) -> MagicMock:
        mocker.patch(
            "fabulous.fabulous_repl.cmd_macro.require_pdk_config",
            return_value=("sky130A", Path("/pdk")),
        )
        return mocker.patch.object(cli.fabulousAPI, "full_fabric_automation")

    def test_forwards_nlp_flags(self, cli: FABulousREPL, mocker: MockerFixture) -> None:
        full_auto = self._patch(cli, mocker)

        run_cmd(cli, "gen_macro full --nlp-only --nlp-area-margin 0.1")

        full_auto.assert_called_once()
        kwargs = full_auto.call_args.kwargs
        assert kwargs["nlp_only"] is True
        assert kwargs["nlp_area_margin"] == pytest.approx(0.1)
        assert kwargs["tile_opt_config"] is None

    def test_forwards_defaults(self, cli: FABulousREPL, mocker: MockerFixture) -> None:
        full_auto = self._patch(cli, mocker)

        run_cmd(cli, "gen_macro full")

        kwargs = full_auto.call_args.kwargs
        assert kwargs["nlp_only"] is False
        assert kwargs["nlp_area_margin"] == pytest.approx(0.05)
        assert kwargs["tile_opt_config"] is None

    def test_forwards_tile_opt_info_as_path(
        self, cli: FABulousREPL, mocker: MockerFixture, tmp_path: Path
    ) -> None:
        full_auto = self._patch(cli, mocker)
        summary = tmp_path / "tile_optimisation_summary.json"
        summary.touch()

        run_cmd(cli, f"gen_macro full --tile-opt-info {summary}")

        tile_opt_config = full_auto.call_args.kwargs["tile_opt_config"]
        assert tile_opt_config == Path(summary)

    def test_fails_when_pdk_not_set(
        self, cli: FABulousREPL, mocker: MockerFixture
    ) -> None:
        mocker.patch(
            "fabulous.fabulous_repl.cmd_macro.require_pdk_config",
            side_effect=EnvironmentNotSet("PDK configuration is not set."),
        )
        full_auto = mocker.patch.object(cli.fabulousAPI, "full_fabric_automation")

        run_cmd(cli, "gen_macro full")

        full_auto.assert_not_called()
        assert cli.exit_code == 1


class TestGenMacroAllTile:
    """`gen_macro all_tile` fans out over the fabric's tiles."""

    def _patch(self, cli: FABulousREPL, mocker: MockerFixture) -> MagicMock:
        mocker.patch(
            "fabulous.fabulous_repl.cmd_macro.require_pdk_config",
            return_value=("sky130A", Path("/pdk")),
        )
        mocker.patch.object(cli.fabulousAPI, "gen_io_pin_order_config")
        return mocker.patch.object(cli.fabulousAPI, "genTileMacro")

    @pytest.mark.parametrize("flags", ["", "--parallel"], ids=["serial", "parallel"])
    def test_hardens_every_tile(
        self, cli: FABulousREPL, mocker: MockerFixture, flags: str
    ) -> None:
        gen_tile_macro_mock = self._patch(cli, mocker)

        run_cmd(cli, f"gen_macro all_tile {flags}".strip())

        hardened = {call.args[0].name for call in gen_tile_macro_mock.call_args_list}
        assert hardened == set(cli.all_tile)

    @pytest.mark.parametrize(
        ("flags", "expected_mode", "expected_die_area"),
        [
            (
                "--fix-width 246",
                OptMode.FIND_MIN_HEIGHT,
                [0, 0, Decimal(246), Decimal(246)],
            ),
            ("--optimise", OptMode.BALANCE, None),
        ],
        ids=["fix-width", "bare-optimise"],
    )
    def test_forwards_flags_to_each_tile(
        self,
        cli: FABulousREPL,
        mocker: MockerFixture,
        flags: str,
        expected_mode: OptMode,
        expected_die_area: list[int | Decimal] | None,
    ) -> None:
        gen_tile_macro_mock = self._patch(cli, mocker)

        run_cmd(cli, f"gen_macro all_tile {flags}")

        assert gen_tile_macro_mock.call_count == len(cli.all_tile)
        for call in gen_tile_macro_mock.call_args_list:
            assert call.kwargs["optimisation"] == expected_mode
            overrides = call.kwargs["custom_config_overrides"]
            if expected_die_area is None:
                assert overrides == {}
            else:
                assert overrides["DIE_AREA"] == expected_die_area

    @pytest.mark.parametrize(
        "command",
        [
            "gen_macro all_tile --io-pin-config pins.yaml",
            f"gen_macro tile {TILE} --parallel",
            "gen_macro tile",
        ],
        ids=["io-pin-config-on-all-tile", "parallel-on-tile", "tile-name-missing"],
    )
    def test_usage_errors(
        self, cli: FABulousREPL, mocker: MockerFixture, command: str
    ) -> None:
        gen_tile_macro_mock = self._patch(cli, mocker)

        run_cmd(cli, command)

        gen_tile_macro_mock.assert_not_called()
        assert cli.exit_code != 0

    @pytest.mark.parametrize("flags", ["", "--parallel"], ids=["serial", "parallel"])
    def test_conflicting_sizing_flags_abort_before_fan_out(
        self, cli: FABulousREPL, mocker: MockerFixture, flags: str
    ) -> None:
        """A bad flag pair fails the command once, not once per tile."""
        gen_tile_macro_mock = self._patch(cli, mocker)

        run_cmd(cli, f"gen_macro all_tile --fix-width 246 --fix-height 245 {flags}")

        gen_tile_macro_mock.assert_not_called()
        assert cli.exit_code != 0


class TestGenMacroResume:
    """`--from`, `--run-tag` and `--last-run` select the LibreLane run to resume."""

    COMMANDS = [
        (f"gen_macro tile {TILE}", "genTileMacro"),
        ("gen_macro all_tile", "genTileMacro"),
        ("gen_macro stitch", "fabric_stitching"),
    ]
    COMMAND_IDS = ["tile", "all_tile", "stitch"]

    def _patch(
        self, cli: FABulousREPL, mocker: MockerFixture, api_method: str
    ) -> MagicMock:
        mocker.patch(
            "fabulous.fabulous_repl.cmd_macro.require_pdk_config",
            return_value=("sky130A", Path("/pdk")),
        )
        mocker.patch.object(cli.fabulousAPI, "gen_io_pin_order_config")
        for tile in cli.fabulousAPI.fabric.get_all_unique_tiles():
            (cli.projectDir / "Tile" / tile.name / "macro" / "final_views").mkdir(
                parents=True, exist_ok=True
            )
        return mocker.patch.object(cli.fabulousAPI, api_method)

    @pytest.mark.parametrize(("command", "api_method"), COMMANDS, ids=COMMAND_IDS)
    @pytest.mark.parametrize(
        ("flags", "expected"),
        [
            ("", {"frm": None, "run_tag": None, "last_run": False}),
            (
                "--from OpenROAD.Floorplan --last-run",
                {"frm": "OpenROAD.Floorplan", "run_tag": None, "last_run": True},
            ),
            (
                "--from OpenROAD.Floorplan --run-tag RUN_1",
                {"frm": "OpenROAD.Floorplan", "run_tag": "RUN_1", "last_run": False},
            ),
            ("--run-tag RUN_1", {"frm": None, "run_tag": "RUN_1", "last_run": False}),
        ],
        ids=["defaults", "from-last-run", "from-run-tag", "run-tag-only"],
    )
    def test_forwards_run_selection(
        self,
        cli: FABulousREPL,
        mocker: MockerFixture,
        command: str,
        api_method: str,
        flags: str,
        expected: dict[str, object],
    ) -> None:
        api_mock = self._patch(cli, mocker, api_method)

        run_cmd(cli, f"{command} {flags}".strip())

        assert cli.exit_code == 0
        assert api_mock.call_args_list
        for call in api_mock.call_args_list:
            assert {k: call.kwargs[k] for k in expected} == expected

    def test_tile_flow_forks_the_selected_run(
        self, cli: FABulousREPL, mocker: MockerFixture, tmp_path: Path
    ) -> None:
        mocker.patch(
            "fabulous.fabulous_repl.cmd_macro.require_pdk_config",
            return_value=("sky130A", Path("/pdk")),
        )
        mocker.patch.object(cli.fabulousAPI, "gen_io_pin_order_config")
        step_dir = tmp_path / "runs" / "RUN_A" / "03-openroad-floorplan"
        step_dir.mkdir(parents=True)
        (step_dir / "state_in.json").write_text(State(metrics={"x": 1}).dumps())
        flow = mocker.MagicMock(design_dir=str(tmp_path))
        mocker.patch.object(
            type(cli.fabulousAPI),
            "tile_flow_cls",
            new_callable=mocker.PropertyMock,
            return_value=mocker.MagicMock(return_value=flow),
        )

        run_cmd(cli, f"gen_macro tile {TILE} --from OpenROAD.Floorplan --last-run")

        assert cli.exit_code == 0
        flow.start.assert_called_once()
        assert flow.start.call_args.kwargs["frm"] == "OpenROAD.Floorplan"
        assert flow.start.call_args.kwargs["with_initial_state"].metrics["x"] == 1
        assert "tag" not in flow.start.call_args.kwargs

    @pytest.mark.parametrize(
        ("command", "own_step", "other_flow_step"),
        [
            (
                f"gen_macro tile {TILE}",
                "FABulous.TileAreaOptimisation",
                "OpenROAD.GlobalRouting",
            ),
            (
                "gen_macro all_tile",
                "FABulous.TileAreaOptimisation",
                "OpenROAD.GlobalRouting",
            ),
            (
                "gen_macro stitch",
                "OpenROAD.GlobalRouting",
                "FABulous.TileAreaOptimisation",
            ),
        ],
        ids=["tile", "all_tile", "stitch"],
    )
    def test_from_completes_the_subcommand_flow_steps(
        self, cli: FABulousREPL, command: str, own_step: str, other_flow_step: str
    ) -> None:
        line = f"{command} --from "

        step_ids = cli.complete("", line, len(line), len(line)).to_strings()

        assert own_step in step_ids
        assert other_flow_step not in step_ids


def test_gen_macro_tile_completer_offers_tile_names(cli: FABulousREPL) -> None:
    """The tile completer still reaches app state from inside the subparser."""
    line = "gen_macro tile "

    names = cli.complete("", line, len(line), len(line)).to_strings()

    assert TILE in names


@pytest.mark.parametrize(
    ("deprecated", "arguments", "api_method", "expected_kwargs"),
    [
        (
            "gen_tile_macro",
            f"{TILE} --optimise",
            "genTileMacro",
            {"optimisation": OptMode.BALANCE},
        ),
        (
            "gen_all_tile_macros",
            "--optimise",
            "genTileMacro",
            {"optimisation": OptMode.BALANCE},
        ),
        ("gen_fabric_macro", "", "fabric_stitching", {}),
        (
            "run_FABulous_eFPGA_macro",
            "--nlp-only",
            "full_fabric_automation",
            {"nlp_only": True},
        ),
    ],
    ids=["tile", "all_tile", "stitch", "full"],
)
@pytest.mark.parametrize("through_tcl", [False, True], ids=["repl", "tcl"])
def test_deprecated_macro_commands_forward(
    cli: FABulousREPL,
    mocker: MockerFixture,
    caplog: pytest.LogCaptureFixture,
    deprecated: str,
    arguments: str,
    api_method: str,
    expected_kwargs: dict[str, object],
    through_tcl: bool,
) -> None:
    """Each pre-subcommand name warns and runs its replacement with its arguments.

    The TCL bridge calls the `do_*` method with a joined string rather than a
    `Statement`, so both entry paths have to reach the replacement.
    """
    mocker.patch(
        "fabulous.fabulous_repl.cmd_macro.require_pdk_config",
        return_value=("sky130A", Path("/pdk")),
    )
    mocker.patch.object(cli.fabulousAPI, "gen_io_pin_order_config")
    api_mock = mocker.patch.object(cli.fabulousAPI, api_method)
    # `gen_macro stitch` raises unless every tile in the fabric is hardened.
    for tile in cli.fabulousAPI.fabric.get_all_unique_tiles():
        (cli.projectDir / "Tile" / tile.name / "macro" / "final_views").mkdir(
            parents=True
        )
    command = f"{deprecated} {arguments}".strip()

    if through_tcl:
        cli.tcl.eval(command)
    else:
        run_cmd(cli, command)

    assert any("deprecated" in r.message.lower() for r in caplog.records)
    assert cli.exit_code == 0
    assert api_mock.call_args_list
    for call in api_mock.call_args_list:
        assert call.kwargs.items() >= expected_kwargs.items()


@pytest.mark.parametrize("through_tcl", [False, True], ids=["repl", "tcl"])
def test_deprecated_macro_command_propagates_failure(
    cli: FABulousREPL, mocker: MockerFixture, through_tcl: bool
) -> None:
    """A failing replacement stops a REPL script and raises in TCL."""
    mocker.patch(
        "fabulous.fabulous_repl.cmd_macro.require_pdk_config",
        return_value=("sky130A", Path("/pdk")),
    )
    mocker.patch.object(cli.fabulousAPI, "gen_io_pin_order_config")
    mocker.patch.object(
        cli.fabulousAPI, "genTileMacro", side_effect=RuntimeError("flow failed")
    )

    if through_tcl:
        with pytest.raises(tk.TclError):
            cli.tcl.eval(f"gen_tile_macro {TILE}")
    else:
        assert cli.onecmd_plus_hooks(f"gen_tile_macro {TILE}")
    assert cli.exit_code != 0


@pytest.mark.parametrize(
    ("unhardened", "stale"),
    [(set(), set()), (set(), {"DROPPED_TILE"}), ({TILE}, set())],
    ids=["all_hardened", "stale_unused_macro", "used_tile_unhardened"],
)
def test_gen_macro_stitch_hands_over_exactly_the_fabric_tiles(
    cli: FABulousREPL,
    mocker: MockerFixture,
    caplog: pytest.LogCaptureFixture,
    unhardened: set[str],
    stale: set[str],
) -> None:
    """Stitch takes the fabric's tiles, ignores stale macros and needs each hardened.

    A tile hardened once and later dropped from the fabric leaves its
    `final_views` behind under `Tile/`, which must not reach the stitching flow.
    """
    mocker.patch(
        "fabulous.fabulous_repl.cmd_macro.require_pdk_config",
        return_value=("sky130A", Path("/pdk")),
    )
    api_mock = mocker.patch.object(cli.fabulousAPI, "fabric_stitching")
    used = {tile.name for tile in cli.fabulousAPI.fabric.get_all_unique_tiles()}
    for name in (used - unhardened) | stale:
        (cli.projectDir / "Tile" / name / "macro" / "final_views").mkdir(parents=True)

    run_cmd(cli, "gen_macro stitch")

    if unhardened:
        assert cli.exit_code != 0
        assert any(TILE in r.message for r in caplog.records if r.levelname == "ERROR")
        api_mock.assert_not_called()
    else:
        assert cli.exit_code == 0
        assert set(api_mock.call_args.args[0]) == used


CUSTOM_PRIM_BELS = [
    "Tile/LUT4AB/LUT4c_frame_config_dffesr.v",
    "Tile/LUT4AB/MUX8LUT_frame_config_mux.v",
]
HAND_WRITTEN_PRIM = "\nmodule keep_me (\n    input a\n);\nendmodule\n"


def custom_prims_file(cli: FABulousREPL) -> str:
    """Return the content of the project's custom primitives file."""
    return (cli.projectDir / "user_design" / "custom_prims.v").read_text()


@pytest.mark.parametrize("absolute", [True, False], ids=["absolute", "relative"])
def test_add_as_custom_prim_adds_blackbox_prims(
    cli: FABulousREPL, absolute: bool
) -> None:
    """Every given RTL file ends up as a blackbox module in custom_prims.v.

    Relative paths are resolved against the project directory, like the other
    REPL commands do.
    """
    paths = [str(cli.projectDir / bel) if absolute else bel for bel in CUSTOM_PRIM_BELS]
    before = custom_prims_file(cli)

    run_cmd(cli, f"add_as_custom_prim {' '.join(paths)}")

    prims = custom_prims_file(cli)
    for bel in CUSTOM_PRIM_BELS:
        module = bel.rsplit("/", 1)[-1].removesuffix(".v")
        assert f"module {module} (" not in before
        assert f"module {module} (" in prims


def test_add_as_custom_prim_is_idempotent(cli: FABulousREPL) -> None:
    """A primitive already present in the file is not appended again."""
    path = str(cli.projectDir / CUSTOM_PRIM_BELS[0])
    run_cmd(cli, f"add_as_custom_prim {path}")
    first = custom_prims_file(cli)

    run_cmd(cli, f"add_as_custom_prim {path}")
    assert custom_prims_file(cli) == first


@pytest.mark.parametrize(
    ("flag", "stale_kept"), [("", True), ("--overwrite", False)], ids=["off", "on"]
)
def test_add_as_custom_prim_overwrite(
    cli: FABulousREPL, flag: str, stale_kept: bool
) -> None:
    """Only `--overwrite` replaces a stale definition, and only that definition."""
    target, neighbour = CUSTOM_PRIM_BELS
    module = target.rsplit("/", 1)[-1].removesuffix(".v")
    neighbour_module = neighbour.rsplit("/", 1)[-1].removesuffix(".v")
    paths = [str(cli.projectDir / bel) for bel in CUSTOM_PRIM_BELS]
    run_cmd(cli, f"add_as_custom_prim {' '.join(paths)}")

    # make the already present definition differ from what the command generates
    prims_path = cli.projectDir / "user_design" / "custom_prims.v"
    prims_path.write_text(
        custom_prims_file(cli).replace(
            f"module {module} (", f"module {module} (\n    input stale_port,"
        )
        + HAND_WRITTEN_PRIM
    )

    run_cmd(cli, f"add_as_custom_prim {flag} {paths[0]}")

    prims = custom_prims_file(cli)
    assert ("stale_port" in prims) is stale_kept
    assert prims.count(f"module {module} (") == 1
    assert prims.count(f"module {neighbour_module} (") == 1
    assert HAND_WRITTEN_PRIM in prims


def test_add_as_custom_prim_overwrite_keeps_content_between_duplicates(
    cli: FABulousREPL,
) -> None:
    """Duplicate definitions are removed without taking the content between them."""
    target, neighbour = CUSTOM_PRIM_BELS
    module = target.rsplit("/", 1)[-1].removesuffix(".v")
    neighbour_module = neighbour.rsplit("/", 1)[-1].removesuffix(".v")
    paths = [str(cli.projectDir / bel) for bel in CUSTOM_PRIM_BELS]
    run_cmd(cli, f"add_as_custom_prim {' '.join(paths)}")

    # a second definition of the same module, with content to preserve in between
    prims_path = cli.projectDir / "user_design" / "custom_prims.v"
    generated = custom_prims_file(cli)
    prims_path.write_text(generated + HAND_WRITTEN_PRIM + generated)

    run_cmd(cli, f"add_as_custom_prim --overwrite {paths[0]}")

    prims = custom_prims_file(cli)
    assert prims.count(f"module {module} (") == 1
    assert prims.count(f"module {neighbour_module} (") == 2
    assert HAND_WRITTEN_PRIM in prims


def test_add_as_custom_prim_overwrite_removes_indented_definition(
    cli: FABulousREPL,
) -> None:
    """Hand-written formatting (indentation, trailing comment) is still matched."""
    target = CUSTOM_PRIM_BELS[0]
    module = target.rsplit("/", 1)[-1].removesuffix(".v")
    prims_path = cli.projectDir / "user_design" / "custom_prims.v"
    prims_path.write_text(
        f"  (* blackbox *)\n"
        f"  module {module} (\n    input stale_port\n  );\n"
        f"  endmodule // {module}\n"
    )

    run_cmd(cli, f"add_as_custom_prim --overwrite {cli.projectDir / target}")

    prims = custom_prims_file(cli)
    assert "stale_port" not in prims
    assert prims.count(f"module {module} (") == 1


def test_add_as_custom_prim_missing_file_errors(cli: FABulousREPL) -> None:
    """A non-existent RTL file is rejected before anything is written."""
    before = custom_prims_file(cli)

    add_prim = cli.get_command_func("add_as_custom_prim")
    assert add_prim is not None

    with pytest.raises(CommandError, match="does_not_exist.v"):
        add_prim("does_not_exist.v")

    assert custom_prims_file(cli) == before


def test_generate_custom_tile_config_roundtrip(
    cli: FABulousREPL, caplog: pytest.LogCaptureFixture
) -> None:
    """The REPL command builds a tile CSV and its generated switch matrix.

    Drives `generate_custom_tile_config` end-to-end: it must write the tile
    CSV, emit the generated switch-matrix list, and register the BEL as a yosys
    blackbox primitive, all without logging errors. Rerunning it in a script
    refuses to replace that output without `--overwrite`;
    `generate_switch_matrix_list` rebuilds the list from the edited tile CSV.
    """
    bel = "LUT4c_frame_config_dffesr.v"
    tile_dir = cli.projectDir / "Tile" / "CustomTile"
    tile_dir.mkdir(parents=True)
    shutil.copy(cli.projectDir / "Tile" / "LUT4AB" / bel, tile_dir / bel)

    run_cmd(cli, f"generate_custom_tile_config {tile_dir}")

    normalize_and_check_for_errors(caplog.text)
    tile_csv = tile_dir / "CustomTile.csv"
    matrix = tile_dir / "CustomTile_switch_matrix.list"
    assert matrix.is_file()
    prims = (cli.projectDir / "user_design" / "custom_prims.v").read_text()
    assert "LUT4c_frame_config_dffesr" in prims

    # A second, prefixed BEL only reaches the list on request.
    tile_csv.write_text(
        tile_csv.read_text().replace(
            f"BEL,./{bel}", f"BEL,./{bel},A_\nBEL,./{bel},B_", 1
        )
    )
    normalize_and_check_for_errors(caplog.text)
    run_cmd(cli, f"generate_custom_tile_config {tile_dir}")
    assert cli.exit_code != 0
    assert "--overwrite" in caplog.text
    assert "B_I0" not in matrix.read_text()
    caplog.clear()
    run_cmd(cli, f"generate_switch_matrix_list --overwrite {tile_dir}")
    assert "B_I0" in matrix.read_text()
    normalize_and_check_for_errors(caplog.text)


@pytest.mark.parametrize(
    ("answer", "replaced"), [("y", True), ("n", False), ("", False)]
)
def test_generate_switch_matrix_list_asks_before_overwriting(
    cli: FABulousREPL, mocker: MockerFixture, answer: str, replaced: bool
) -> None:
    """In the interactive shell, an existing list is only replaced on a yes."""
    bel = "LUT4c_frame_config_dffesr.v"
    tile_dir = cli.projectDir / "Tile" / "CustomTile"
    tile_dir.mkdir(parents=True)
    shutil.copy(cli.projectDir / "Tile" / "LUT4AB" / bel, tile_dir / bel)
    run_cmd(cli, f"generate_custom_tile_config {tile_dir}")
    matrix = tile_dir / "CustomTile_switch_matrix.list"
    matrix.write_text("# mine\n")
    cli.interactive = True
    ask = mocker.patch.object(cli, "read_input", return_value=answer)

    run_cmd(cli, f"generate_switch_matrix_list {tile_dir}")

    assert str(matrix) in ask.call_args.args[0]
    assert (matrix.read_text() != "# mine\n") is replaced


@pytest.fixture(params=[HDLType.VERILOG, HDLType.VHDL], ids=["verilog", "vhdl"])
def dsp_cli(
    request: pytest.FixtureRequest,
    project_factory: Callable[..., Path],
    monkeypatch: pytest.MonkeyPatch,
) -> FABulousREPL:
    """A REPL on a project in each HDL, with the wide MULADD BEL in Tile/DSPblk."""
    lang: HDLType = request.param
    # Loading a VHDL fabric already needs GHDL to parse the BELs.
    if lang is HDLType.VHDL and shutil.which("ghdl") is None:
        pytest.skip("ghdl not on PATH")
    project = project_factory(lang=lang)
    init_context(project)
    use_core_only_plugins(monkeypatch)
    cli = FABulousREPL(lang, force=False, interactive=False, verbose=False, debug=True)
    run_cmd(cli, "load_fabric")
    bel = MULADD_VHDL_SRC if lang is HDLType.VHDL else MULADD_SRC
    tile_dir = project / "Tile" / "DSPblk"
    tile_dir.mkdir(parents=True)
    shutil.copy(bel, tile_dir / bel.name)
    return cli


def test_generate_supertile_rtl(
    dsp_cli: FABulousREPL, caplog: pytest.LogCaptureFixture
) -> None:
    """A BEL over the tile budget generates a supertile whose RTL builds.

    Drives the full path: `generate_custom_tile_config` on a wide BEL emits a
    supertile and registers it in fabric.csv, then `load_fabric` + `gen_tile`
    generate every subtile and supertile RTL artefact without logging errors.
    `gen_tile` (not `gen_fabric`) is used because the supertile is registered
    as a tile definition but not placed in the fabric grid.
    """
    cli, ext = dsp_cli, dsp_cli.extension
    tile_dir = cli.projectDir / "Tile" / "DSPblk"
    # An entry from when the tile was a single tile cannot load a supertile, so
    # registration replaces it.
    text = cli.csvFile.read_text()
    entry = "Tile,./Tile/DSPblk/DSPblk.csv\n"
    cli.csvFile.write_text(text.replace("ParametersEnd", f"{entry}ParametersEnd", 1))

    # Running twice must not register the supertile in fabric.csv twice.
    run_cmd(cli, f"generate_custom_tile_config {tile_dir}")
    run_cmd(cli, f"generate_custom_tile_config --overwrite {tile_dir}")
    fabric_csv = cli.csvFile.read_text().splitlines()
    assert "Tile,./Tile/DSPblk/DSPblk.csv" not in fabric_csv
    assert sum("DSPblk/DSPblk.csv" in ln for ln in fabric_csv) == 1
    assert sum("DSPblk_sub0.csv" in ln for ln in fabric_csv) == 1
    run_cmd(cli, "load_fabric")
    run_cmd(cli, "gen_tile DSPblk")
    # Regenerating after gen_tile replaces the earlier output, tile RTL included.
    run_cmd(cli, f"generate_custom_tile_config --overwrite {tile_dir}")
    assert not (tile_dir / f"DSPblk.{ext}").exists()
    fabric_csv = cli.csvFile.read_text().splitlines()
    assert sum("DSPblk/DSPblk.csv" in ln for ln in fabric_csv) == 1
    run_cmd(cli, "load_fabric")
    run_cmd(cli, "gen_tile DSPblk")

    normalize_and_check_for_errors(caplog.text)
    # Supertile + all three subtiles produced RTL.
    assert (tile_dir / f"DSPblk.{ext}").is_file()
    assert (tile_dir / f"DSPblk_switch_matrix.{ext}").is_file()
    for i in range(3):
        sub = tile_dir / f"DSPblk_sub{i}"
        assert (sub / f"DSPblk_sub{i}.{ext}").is_file()
        assert (sub / f"DSPblk_sub{i}_switch_matrix.{ext}").is_file()

    # Subtile lists come from the supertile split, not from the subtile CSV.
    sub_list = tile_dir / "DSPblk_sub0" / "DSPblk_sub0_switch_matrix.list"
    before = sub_list.read_text()
    run_cmd(cli, f"generate_switch_matrix_list --overwrite {tile_dir / 'DSPblk_sub0'}")
    assert cli.exit_code != 0
    assert sub_list.read_text() == before


@pytest.mark.slow
def test_generated_supertile_elaborates(
    dsp_cli: FABulousREPL, caplog: pytest.LogCaptureFixture
) -> None:
    """The generated supertile RTL stack elaborates in a simulator.

    Generates the supertile, then compiles the whole stack (supertile wrapper +
    switch matrix + ConfigMem, all subtiles, the MULADD BEL and the fabric model
    primitives) with iverilog or GHDL. A clean elaboration proves the generated
    modules link with no undeclared modules, port mismatches or width errors.
    """
    cli, ext = dsp_cli, dsp_cli.extension
    tool = shutil.which("iverilog" if ext == "v" else "ghdl")
    if tool is None:
        pytest.skip(f"no simulator for .{ext} on PATH")
    tile_dir = cli.projectDir / "Tile" / "DSPblk"

    run_cmd(cli, f"generate_custom_tile_config {tile_dir}")
    run_cmd(cli, "load_fabric")
    run_cmd(cli, "gen_tile DSPblk")
    normalize_and_check_for_errors(caplog.text)

    sources = [
        cli.projectDir / "Fabric" / f"models_pack.{ext}",
        tile_dir / f"MULADD.{ext}",
        tile_dir / f"DSPblk_ConfigMem.{ext}",
        tile_dir / f"DSPblk_switch_matrix.{ext}",
        *sorted(tile_dir.glob(f"DSPblk_sub*/*.{ext}")),
        tile_dir / f"DSPblk.{ext}",
    ]
    srcs = [str(s) for s in sources]
    if ext == "v":
        out = str(tile_dir / "dspblk.out")
        steps = [[tool, "-g2012", "-s", "DSPblk", "-o", out, *srcs]]
    else:
        work = ["--std=08", f"--workdir={tile_dir}"]
        # --elab-run fully elaborates also on GHDL's mcode backend, where -e
        # does not, and --warn-error fails on unbound components.
        elab = [tool, "--elab-run", *work, "--warn-error", "DSPblk", "--no-run"]
        steps = [[tool, "-a", *work, *srcs], elab]
    for cmd in steps:
        result = subprocess.run(
            cmd, check=False, capture_output=True, text=True, cwd=tile_dir
        )
        assert result.returncode == 0, f"{cmd[1]} failed:\n{result.stderr}"
