"""Gate-level (mixed-level) simulation of the demo FABulous user design.

The behavioural fabric wrapper ``eFPGA_top`` (with its configuration
controller) is kept, but the inner fabric core ``eFPGA`` and its tiles are
swapped for the post-place-and-route netlists hardened by the GDS / LibreLane
flow, linked against the PDK standard-cell models. The project's own
``<design>_tb.v`` then drives the mixed-level DUT unchanged, the same testbench
the RTL ``run_simulation`` uses. ``--gl-design`` names the design.

The template design is placed by a generated ``top_wrapper.v``. Any other design is
its own top module and is placed by ``user_design/<design>.pcf``.

Marked ``@pytest.mark.gl`` and skipped from the default suite. Opt in with
``pytest --gl --gl-fabric-project=<path>`` and a Nix toolchain that provides
iverilog plus the PDK cell models (see the GL fixtures in this directory's
:mod:`conftest` for layout expectations).
"""

# cspell:words netlist iverilog pnr hdl

import pytest

from fabulous.fabulous_repl.fabulous_repl import FABulousREPL
from tests.conftest import run_cmd
from tests.fabric_gen_test.integration_test.conftest import compile_user_design

_TEMPLATE_DESIGN = "sequential_16bit_en"


@pytest.mark.gl
def test_gl_simulation_demo(
    cli: "FABulousREPL",
    pytestconfig: pytest.Config,
) -> None:
    """Compile the project's design and gate-level simulate it through ``--gl``.

    ``cli`` is bound to the per-test copy of the hardened project via the
    ``fabulous_project`` override, so the ``Fabric/macro/final_views`` netlists
    in that copy are what ``run_simulation --gl`` resolves.
    """
    project = cli.project_dir
    user_design_dir = project / "user_design"
    design = pytestconfig.getoption("gl_design")

    user_design = user_design_dir / f"{design}.v"

    run_cmd(cli, "run_FABulous_fabric")
    if design == _TEMPLATE_DESIGN:
        run_cmd(
            cli,
            f"gen_user_design_wrapper {user_design} user_design/top_wrapper.v",
        )
        run_cmd(cli, f"compile_design {user_design}")
    else:
        compile_user_design(
            cli=cli,
            user_design=user_design,
            design_name=design,
            pcf=user_design_dir / f"{design}.pcf",
            carry="none",
        )

    bitstream = user_design.with_suffix(".bin")
    if not bitstream.exists():
        raise FileNotFoundError(f"compile_design did not produce {bitstream}")

    sim_lib_args = "".join(
        f" --gl-sim-libs {lib}" for lib in pytestconfig.getoption("gl_sim_libs")
    )
    sdf_corner = pytestconfig.getoption("gl_sdf_corner")
    sdf_args = f" --gl-sdf-corner {sdf_corner}" if sdf_corner else ""
    run_cmd(
        cli,
        f"run_simulation --gl fst user_design/{design}.bin{sim_lib_args}{sdf_args}",
    )

    # run_cmd routes through cmd2, which swallows the CalledProcessError raised
    # when the Taskfile (iverilog/vvp) fails, so assert on the exit code and the
    # waveform artifact rather than relying on the command to propagate.
    assert cli.exit_code == 0, "run_simulation --gl reported a non-zero exit code"
    waveform = project / "Test" / "build" / f"{design}_gl.fst"
    if not waveform.exists():
        raise FileNotFoundError(
            f"gate-level simulation did not produce a waveform at {waveform}"
        )
