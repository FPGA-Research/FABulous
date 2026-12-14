"""Global pytest configuration and fixtures for all FABulous tests."""

import hashlib
import os
import shutil
import subprocess
import weakref
from collections.abc import Callable, Generator
from pathlib import Path
from typing import Protocol

import pytest
from _pytest.logging import LogCaptureFixture
from cocotb_tools.runner import get_runner
from loguru import logger

import fabulous.fabulous
import fabulous.fabulous_settings
from fabulous.fabric_definition.bel import Bel
from fabulous.fabric_definition.configmem import ConfigMem
from fabulous.fabric_definition.define import (
    FRAME_BITS_PER_ROW,
    IO,
    MAX_FRAMES_PER_COL,
    Direction,
    HDLType,
    Side,
)
from fabulous.fabric_definition.fabric import Fabric
from fabulous.fabric_definition.port import TilePort
from fabulous.fabric_definition.switch_matrix import SwitchMatrix
from fabulous.fabric_definition.tile import Tile
from fabulous.fabulous_repl.fabulous_repl import FABulousREPL
from fabulous.fabulous_repl.helper import create_project, setup_logger
from fabulous.fabulous_settings import init_context, reset_context
from fabulous.plugins.manager import PluginManager
from fabulous.tools.ghdl import GhdlTool
from fabulous.tools.tool import Tool
from fabulous.tools.yosys import YosysTool

_REAL_SUBPROCESS_RUN = subprocess.run
_REAL_TOOL_RUN = Tool.run.__func__
PASSTHROUGH_SUBPROCESS_RUNS: weakref.WeakSet[Callable[..., object]] = weakref.WeakSet()

VERILOG_SOURCE_PATH = (
    Path(__file__).parent.parent
    / "fabulous"
    / "fabric_files"
    / "FABulous_project_template_verilog"
)

VHDL_SOURCE_PATH = (
    Path(__file__).parent.parent
    / "fabulous"
    / "fabric_files"
    / "FABulous_project_template_vhdl"
)

SIM_FOR_SUFFIX: dict[str, str] = {
    ".v": "verilator",
    ".sv": "verilator",
    ".vhdl": "ghdl",
    ".vhd": "ghdl",
}

GHDL_FLAGS: list[str] = ["--std=08", "--ieee=synopsys"]


class CocotbRunner(Protocol):
    """Callable Protocol for our cocotb runner fixture.

    The runner is called with keyword-only arguments. Protocol structural typing
    allows any compatible callable to satisfy this contract.
    """

    def __call__(
        self,
        *,
        sources: list[Path],
        hdl_top_level: str,
        test_module_path: Path,
        coverage: bool = False,
    ) -> None:  # pragma: no cover - typing only
        ...


@pytest.fixture
def cocotb_runner(tmp_path: Path, request: pytest.FixtureRequest) -> CocotbRunner:
    """Factory fixture to create cocotb runners for RTL simulation."""
    coverage_enabled = request.config.getoption("--hdl-coverage", default=False)

    def _create_runner(
        sources: list[Path],
        hdl_top_level: str,
        test_module_path: Path,
        *,
        coverage: bool = False,
    ) -> None:
        """Build and run a cocotb simulation.

        Inject correct model pack file for each language (verilog: models_pack.v,
        vhdl: models_pack.vhdl) if not already supplied, replacing the previous
        reference to a non-existent tests/testdata directory.
        """
        if not sources:
            raise ValueError("No HDL sources provided")

        lang = {p.suffix for p in sources}
        if len(lang) > 1:
            raise ValueError("All source files must have the same HDL language suffix")
        hdl_toplevel_lang = lang.pop()
        if hdl_toplevel_lang not in SIM_FOR_SUFFIX:
            raise ValueError(f"Unsupported HDL language: {hdl_toplevel_lang}")

        sim = SIM_FOR_SUFFIX[hdl_toplevel_lang]
        enable_coverage = coverage or coverage_enabled

        # Ensure model pack file is present for primitives if not explicitly provided
        if sim == "verilator":
            model_pack_path = VERILOG_SOURCE_PATH / "Fabric" / "models_pack.v"
        else:
            model_pack_path = VHDL_SOURCE_PATH / "Fabric" / "models_pack.vhdl"

        # Only add if not already one of the provided sources (compare resolved paths)
        resolved_sources = {p.resolve() for p in sources}
        if (
            model_pack_path.exists()
            and model_pack_path.resolve() not in resolved_sources
        ):
            sources.insert(0, model_pack_path)

        # Avoid errors when reading 'X'/'Z' by telling cocotb how to resolve them
        os.environ.setdefault("COCOTB_RESOLVE_X", "ZEROS")

        runner = get_runner(sim)

        test_dir = tmp_path / "tests"
        test_dir.mkdir(exist_ok=True)
        shutil.copy(test_module_path, test_dir / test_module_path.name)

        build_dir = tmp_path / "cocotb_build"

        if sim == "verilator":
            build_args = ["-Wno-fatal", "--timing", "-CFLAGS", "-O0"]
            if enable_coverage:
                build_args.append("--coverage")
            runner.build(
                sources=sources,
                hdl_toplevel=hdl_top_level,
                always=True,
                build_dir=build_dir,
                defines={"NOTIMESCALE": 1},
                timescale=("1ns", "1ps"),
                build_args=build_args,
            )
        else:
            # GHDL converts identifiers to lowercase for elaboration and execution
            hdl_top_level = hdl_top_level.lower()
            runner.build(
                sources=sources,
                hdl_toplevel=hdl_top_level,
                always=True,
                build_dir=build_dir,
                defines={"NOTIMESCALE": 1},
                build_args=GHDL_FLAGS,
                timescale=("1ns", "1ps"),
            )

            # GHDL mcode backend requires running from the build directory.
            shutil.copy(test_module_path, build_dir / test_module_path.name)
            test_dir = build_dir

        # GHDL mcode backend requires --std and --ieee flags during run as well,
        # otherwise it cannot find entities compiled with those options.
        test_args = GHDL_FLAGS if sim == "ghdl" else []

        runner.test(
            hdl_toplevel=hdl_top_level,
            test_module=test_module_path.stem,
            build_dir=build_dir,
            test_dir=test_dir,
            test_args=test_args,
        )

        # Collect Verilator coverage data if enabled.
        # Verilator writes coverage.dat to test_dir (the simulation working directory).
        if enable_coverage and sim == "verilator":
            cov_src = test_dir / "coverage.dat"
            if cov_src.exists():
                cov_dest = Path(__file__).parent.parent / "coverage_hdl"
                cov_dest.mkdir(exist_ok=True)
                shutil.copy(cov_src, cov_dest / f"{test_module_path.stem}.dat")

    return _create_runner


def sjump_port(
    name: str,
    in_out: IO,
    wire_count: int = 2,
    x_offset: int = 0,
    y_offset: int = 0,
) -> TilePort:
    """Build an SJUMP port.

    OUTPUT ports drive `source_name`; INPUT ports terminate at
    `destination_name`. SJUMP ports carry zero offsets, which is exactly the
    case the width fix in `expand_port_info*` has to handle.
    """
    return TilePort(
        name=name,
        io_direction=in_out,
        width=wire_count,
        side_of_tile=Side.ANY,
        wire_direction=Direction.SJUMP,
        source_name=name if in_out == IO.OUTPUT else "NULL",
        x_offset=x_offset,
        y_offset=y_offset,
        destination_name=name if in_out == IO.INPUT else "NULL",
        wire_count=wire_count,
    )


def make_empty_tile(
    name: str,
    ports: list[TilePort] | None = None,
    *,
    tile_dir: Path = Path(),
    matrix_dir: Path = Path(),
    pin_order_config: dict | None = None,
    config_bits: int = 0,
    frame_bits_per_row: int = FRAME_BITS_PER_ROW,
    max_frames_per_col: int = MAX_FRAMES_PER_COL,
) -> Tile:
    """Build a minimal Tile usable inside a SuperTile.tile_map.

    Passing `pin_order_config={}` skips the GDS pin-order import; the `None`
    default preserves the original behaviour for callers that don't care.
    `config_bits` sets the switch matrix's declared config-bit count and gives
    the tile the default mapping of those bits.
    """
    return Tile(
        name=name,
        ports=ports or [],
        bels=[],
        tile_dir=tile_dir,
        switch_matrix=SwitchMatrix(
            matrix_file=matrix_dir, connections={}, hdl_config_bits=config_bits or None
        ),
        gen_ios=[],
        user_clk=False,
        pin_order_config=pin_order_config,
        config_mem=ConfigMem.default(
            config_bits,
            frame_bits_per_row=frame_bits_per_row,
            max_frames_per_col=max_frames_per_col,
            source=Path("ConfigMem.csv"),
        ),
    )


def make_muladd_bel(internal: list[tuple[str, IO]], *, prefix: str = "SUPER_") -> Bel:
    """Build a MULADD-style supertile BEL with only its internal pins populated."""
    return Bel(
        src=Path("MULADD.v"),
        prefix=prefix,
        module_name="MULADD",
        internal=internal,
        external=[],
        config_port=[],
        shared_port=[],
        config_bit=0,
        bel_map={},
        user_clk=False,
        ports_vectors={},
        carry={},
        local_shared={},
    )


def pytest_addoption(parser: pytest.Parser) -> None:  # type: ignore[name-defined]
    """Register opt-in flags for the marker-gated test buckets.

    Usage:
        pytest --runslow
        pytest --gl --gl-fabric-project=<path>
        pytest --hdl-coverage

    Without these flags, tests marked ``@pytest.mark.slow`` /
    ``@pytest.mark.gl`` are excluded via the default ``addopts`` filter in
    ``pyproject.toml``.
    """
    parser.addoption(
        "--runslow",
        action="store_true",
        default=False,
        help="run tests marked as slow (overrides default '-m not slow')",
    )
    parser.addoption(
        "--gl",
        action="store_true",
        default=False,
        help="run gate-level (GL) simulation tests; requires a fabric project "
        "hardened by the GDS flow (see --gl-fabric-project)",
    )
    parser.addoption(
        "--gl-fabric-project",
        action="store",
        default=None,
        help="path to a FABulous project that has been run through "
        "`gen_macro stitch` (must contain Fabric/macro/final_views/). "
        "May also be supplied via the FAB_GL_FABRIC_PROJECT env var. "
        "Typically the unpacked `fabric-output-<pdk>` artifact from "
        "gds-flow-ci.yml.",
    )
    parser.addoption(
        "--hdl-coverage",
        action="store_true",
        default=False,
        help="enable Verilator structural coverage for Verilog BEL tests",
    )


def pytest_configure(config: pytest.Config) -> None:  # type: ignore[name-defined]
    user_args = config.invocation_params.args
    if any(a.startswith(("-m", "--markexpr")) for a in user_args):
        return
    exclude = []
    if not config.getoption("runslow"):
        exclude.append("not slow")
    if not config.getoption("gl"):
        exclude.append("not gl")
    config.option.markexpr = " and ".join(exclude)


def normalize(block: str) -> list[str]:
    """Normalize a block of text to perform comparison.

    Strip newlines from the very beginning and very end, then split into separate lines
    and strip trailing whitespace from each line.
    """
    assert isinstance(block, str)
    block = block.strip("\n")
    return [line.rstrip() for line in block.splitlines()]


def run_cmd(app: FABulousREPL, cmd: str) -> None:
    """Run a command in the given FABulousREPL instance."""
    app.onecmd_plus_hooks(cmd)


def normalize_and_check_for_errors(caplog_text: str) -> list[str]:
    """Normalize a block of text and check for errors."""
    log = normalize(caplog_text)
    assert not any("ERROR" in line for line in log), "Error found in log messages"
    return log


def make_fabric_from_grid(grid: list[list[Tile | None]]) -> Fabric:
    """Build a real Fabric from a row-major grid of Tile/None positions.

    `number_of_rows`/`number_of_columns` are derived from the grid shape and
    `tile_dic`` gets one entry per distinct tile name, so the fabric behaves
    like a CSV-parsed one without going through the parser.

    Parameters
    ----------
    grid : list[list[Tile | None]]
        Row-major tile placement; `None` marks an empty (NULL) cell.

    Returns
    -------
    Fabric
        A real Fabric populated from the grid.
    """
    tile_dic: dict[str, Tile] = {}
    for row in grid:
        for tile in row:
            if tile is not None:
                tile_dic.setdefault(tile.name, tile)
    return Fabric(
        fabric_dir=Path("/tmp"),
        tile=grid,
        number_of_rows=len(grid),
        number_of_columns=len(grid[0]) if grid else 0,
        tile_dic=tile_dic,
    )


@pytest.fixture(scope="session")
def _yosys_json_cache() -> dict[str, bytes]:
    """Session cache mapping BEL Verilog hashes to Yosys JSON bytes."""
    return {}


@pytest.fixture(scope="session")
def _ghdl_verilog_cache() -> dict[str, str]:
    """Session cache mapping BEL VHDL hashes to GHDL-synthesised Verilog text."""
    return {}


def _shared_cache_dir(namespace: str) -> Path | None:
    """Return a cross-process cache directory when `FABULOUS_TEST_CACHE_DIR` is set."""
    root = os.environ.get("FABULOUS_TEST_CACHE_DIR")
    if not root:
        return None
    cache_dir = Path(root) / namespace
    cache_dir.mkdir(parents=True, exist_ok=True)
    return cache_dir


def _atomic_write_bytes(dest: Path, data: bytes) -> None:
    """Write `data` atomically so concurrent workers never read partial bytes."""
    tmp = dest.with_name(f".{dest.name}.{os.getpid()}.tmp")
    tmp.write_bytes(data)
    tmp.replace(dest)


@pytest.fixture(autouse=True)
def cache_bel_synthesis(
    _yosys_json_cache: dict[str, bytes],
    _ghdl_verilog_cache: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Memoise Yosys and GHDL BEL synthesis by source content across the test suite.

    Each unique BEL source is synthesised by the real tool once per process (or
    once per runner when `FABULOUS_TEST_CACHE_DIR` is set). Any test that mocks
    `subprocess.run` or `Tool.run`, or passes empty/missing files, bypasses the
    cache and hits the real method untouched.
    """
    real_convert = YosysTool.convert_to_json.__func__
    real_synth = GhdlTool.synthesize_to_verilog.__func__
    yosys_disk_dir = _shared_cache_dir("yosys_bel_json")
    ghdl_disk_dir = _shared_cache_dir("ghdl_bel_verilog")

    def _is_tool_mocked(cls: type[YosysTool] | type[GhdlTool]) -> bool:
        subprocess_mocked = (
            subprocess.run is not _REAL_SUBPROCESS_RUN
            and subprocess.run not in PASSTHROUGH_SUBPROCESS_RUNS
        )
        return (
            subprocess_mocked
            or getattr(cls.run, "__func__", None) is not _REAL_TOOL_RUN
        )

    def cached_convert_to_json(
        cls: type[YosysTool], verilog_input: Path, json_output: Path
    ) -> None:
        if (
            _is_tool_mocked(cls)
            or not verilog_input.is_file()
            or verilog_input.stat().st_size == 0
        ):
            real_convert(cls, verilog_input, json_output)
            return

        digest = hashlib.sha256(
            f"{cls.executable()}\0".encode() + verilog_input.read_bytes()
        ).hexdigest()

        cached = _yosys_json_cache.get(digest)
        if cached is None and yosys_disk_dir is not None:
            disk_file = yosys_disk_dir / f"{digest}.json"
            if disk_file.is_file():
                cached = disk_file.read_bytes()
                _yosys_json_cache[digest] = cached

        if cached is not None:
            json_output.write_bytes(cached)
            return

        real_convert(cls, verilog_input, json_output)
        if json_output.is_file():
            data = json_output.read_bytes()
            _yosys_json_cache[digest] = data
            if yosys_disk_dir is not None:
                _atomic_write_bytes(yosys_disk_dir / f"{digest}.json", data)

    def cached_synthesize_to_verilog(
        cls: type[GhdlTool], vhdl_file: Path, models_pack: Path, std: str = "08"
    ) -> str:
        if (
            _is_tool_mocked(cls)
            or not vhdl_file.is_file()
            or not models_pack.is_file()
            or vhdl_file.stat().st_size == 0
        ):
            return real_synth(cls, vhdl_file, models_pack, std)

        digest = hashlib.sha256(
            f"{cls.executable()}\0{std}\0{vhdl_file.stem}\0".encode()
            + vhdl_file.read_bytes()
            + b"\0"
            + models_pack.read_bytes()
        ).hexdigest()

        cached = _ghdl_verilog_cache.get(digest)
        if cached is None and ghdl_disk_dir is not None:
            disk_file = ghdl_disk_dir / f"{digest}.v"
            if disk_file.is_file():
                cached = disk_file.read_text(encoding="utf-8")
                _ghdl_verilog_cache[digest] = cached

        if cached is not None:
            return cached

        verilog: str = real_synth(cls, vhdl_file, models_pack, std)
        _ghdl_verilog_cache[digest] = verilog
        if ghdl_disk_dir is not None:
            _atomic_write_bytes(ghdl_disk_dir / f"{digest}.v", verilog.encode("utf-8"))
        return verilog

    monkeypatch.setattr(
        YosysTool, "convert_to_json", classmethod(cached_convert_to_json)
    )
    monkeypatch.setattr(
        GhdlTool, "synthesize_to_verilog", classmethod(cached_synthesize_to_verilog)
    )


@pytest.fixture(autouse=True)
def fabulous_test_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Generator[None]:
    """Set up global test environment for FABulous tests."""
    fabulous_root = str(Path(__file__).resolve().parent.parent / "FABulous")

    # FAB_GL_FABRIC_PROJECT selects the hardened project for the GL suite; it
    # is test-control input, not project state, so it must survive the scrub.
    # FAB_YOSYS_PATH names the toolchain's yosys binary. The Nix shell ships
    # the FABulous-capable build as `fab-yosys` next to a stock `yosys` that
    # lacks the fabulous primitives, so dropping it selects the wrong tool.
    preserved_keys = ("FAB_GL_FABRIC_PROJECT", "FAB_YOSYS_PATH")
    for key in list(os.environ.keys()):
        if key.startswith("FAB_") and key not in preserved_keys:
            monkeypatch.delenv(key, raising=False)

    fake_user_config_dir = tmp_path / ".fabulous"

    monkeypatch.setenv("FAB_ROOT", fabulous_root)
    monkeypatch.setenv("FABULOUS_TESTING", "TRUE")
    monkeypatch.chdir(tmp_path)
    # `Path.home` is a classmethod: a bare lambda breaks `Path.home()`, which the
    # timing tools call for their scratch files.
    monkeypatch.setattr(Path, "home", classmethod(lambda _: tmp_path))
    monkeypatch.setattr(
        fabulous.fabulous_settings, "FAB_USER_CONFIG_DIR", fake_user_config_dir
    )
    monkeypatch.setattr(fabulous.fabulous, "FAB_USER_CONFIG_DIR", fake_user_config_dir)
    monkeypatch.setattr(
        fabulous.fabulous_settings.ciel.manage,
        "enable",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(
        fabulous.fabulous_settings,
        "get_ciel_home",
        lambda: str(tmp_path / ".ciel"),
    )
    (tmp_path / ".ciel" / "ihp-sg13").mkdir(parents=True, exist_ok=True)
    setup_logger(0, False)

    yield

    reset_context()


def make_default_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Create a fresh empty Verilog project and point ``FAB_PROJ_DIR`` at it.

    Shared by the base ``fabulous_project`` fixture and any nested-conftest
    override that needs to reproduce the default (non-overridden) behaviour
    without re-entering the fixture by name.
    """
    project_dir = tmp_path / "test_project"
    monkeypatch.setenv("FAB_PROJ_DIR", str(project_dir))
    create_project(project_dir)
    return project_dir


@pytest.fixture
def fabulous_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A FABulous project the ``cli`` fixture should bind to.

    Default behaviour creates a fresh empty Verilog project under
    ``tmp_path``. Override this fixture in a nested conftest to point ``cli``
    at a different project — e.g. the GL suite overrides it to return the
    per-test copy of a hardened LibreLane project. The override is what lets
    GL tests reuse the global ``cli`` fixture without any further plumbing.
    """
    return make_default_project(tmp_path, monkeypatch)


def use_core_only_plugins(monkeypatch: pytest.MonkeyPatch) -> None:
    """Restrict a REPL built after this call to the built-in plugins.

    Full discovery would pick up whatever plugins happen to be installed in the
    developer's environment, so a test result would depend on the machine.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        The patcher whose scope the restriction lasts for.
    """
    monkeypatch.setattr(
        PluginManager, "create", lambda *_a, **_kw: PluginManager.core_only()
    )


@pytest.fixture
def cli(fabulous_project: Path, monkeypatch: pytest.MonkeyPatch) -> FABulousREPL:
    """Create a FABulous CLI instance bound to ``fabulous_project``."""
    init_context(fabulous_project)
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
    return cli


@pytest.fixture(autouse=True)
def cleanup_logger() -> Generator[None]:
    """Ensure logger is properly cleaned up.

    Run after each test to prevent 'logging to closed file' errors when tests exit
    quickly.
    """
    yield
    logger.remove()


@pytest.fixture
def caplog(caplog: LogCaptureFixture) -> LogCaptureFixture:
    """Caplog fixture that integrates with loguru."""
    logger.add(
        caplog.handler,
        format="{message}",
        level=0,
        filter=lambda record: record["level"].no >= caplog.handler.level,
        enqueue=False,  # Set to 'True' if your test is spawning child processes.
    )
    return caplog


@pytest.fixture
def project_factory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Callable[..., Path]:
    """Return a callable that creates a FABulous project in a temp directory.

    The returned callable accepts `lang` to choose Verilog vs VHDL and an
    optional `name` for the directory (default `test_project`). It also
    chdirs into the temp directory and sets `FAB_PROJ_DIR` via monkeypatch
    so context lookups resolve to the newly created project.
    """

    def _create(lang: HDLType = HDLType.VERILOG, name: str = "test_project") -> Path:
        project_dir = tmp_path / name
        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv("FAB_PROJ_DIR", str(project_dir))
        create_project(project_dir, lang=lang)
        return project_dir

    return _create


@pytest.fixture
def project(project_factory: Callable[..., Path]) -> Path:
    """Verilog FABulous project in a temp directory."""
    return project_factory()


@pytest.fixture
def project_vhdl(project_factory: Callable[..., Path]) -> Path:
    """VHDL FABulous project in a temp directory."""
    return project_factory(lang=HDLType.VHDL)
