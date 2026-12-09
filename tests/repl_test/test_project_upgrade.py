"""Tests for the bottom-left origin migration of a project."""

from pathlib import Path

import pytest
from dotenv import set_key
from pytest_mock import MockerFixture

from fabulous.custom_exception import ProjectUpgradeError
from fabulous.fabulous_repl.helper import update_project_version
from fabulous.fabulous_repl.project_upgrade import upgrade_to_bottom_left_origin
from fabulous.fabulous_settings import init_context, reset_context

DSP_WITH_SUPERTILE_BEL = (
    "SuperTILE,DSP\nBEL,./DSP_bot/MULADD.v,ST_\nDSP_top\nDSP_bot\nEndSuperTILE\n"
)


def placed_design(bels: list[str]) -> str:
    instances = "".join(
        f'    (* keep, BEL="{bel}" *) FABULOUS_LC lc{i}_i ();\n'
        for i, bel in enumerate(bels)
    )
    return f"module placed;\n{instances}endmodule\n"


@pytest.fixture
def top_left_project(project: Path) -> Path:
    """Template project made by FABulous 2.3.1 with a supertile BEL."""
    set_key(project / ".FABulous" / ".env", "FAB_PROJ_VERSION", "2.3.1")
    (project / "user_design" / "top_wrapper.v").unlink()
    (project / "Tile" / "DSP" / "DSP.csv").write_text(DSP_WITH_SUPERTILE_BEL)
    reset_context()
    init_context(project_dir=project)
    return project


@pytest.mark.parametrize("suffix", [".v", ".sv"])
@pytest.mark.parametrize(
    ("old_bel", "new_bel"),
    [
        pytest.param("X0Y1.A", "X0Y14.A", id="io-tile"),
        pytest.param("X1Y14.D", "X1Y1.D", id="lut-tile"),
        pytest.param("X6Y2.B", "X6Y13.B", id="supertile"),
    ],
)
def test_upgrade_renames_bel(
    top_left_project: Path, suffix: str, old_bel: str, new_bel: str
) -> None:
    design = top_left_project / "user_design" / f"placed{suffix}"
    design.write_text(placed_design([old_bel, "X0Y1.B"]))

    upgrade_to_bottom_left_origin(top_left_project)

    assert design.read_text() == placed_design([new_bel, "X0Y14.B"])
    assert design.with_name(f"{design.name}.bak").read_text() == placed_design(
        [old_bel, "X0Y1.B"]
    )


def test_second_update_project_version_is_noop(
    top_left_project: Path, mocker: MockerFixture
) -> None:
    mocker.patch("fabulous.fabulous_repl.helper.version", return_value="2.4.0")
    design = top_left_project / "user_design" / "placed.v"
    design.write_text(placed_design(["X0Y1.A"]))

    assert update_project_version(top_left_project)
    assert update_project_version(top_left_project)

    assert design.read_text() == placed_design(["X0Y14.A"])


@pytest.mark.parametrize(
    ("bad_design", "error"),
    [
        pytest.param(placed_design(["X99Y1.A"]), r"X99Y1\.A", id="unknown-bel"),
        pytest.param(
            'module placed;\n`include "cells.vh"\nendmodule\n',
            r"cells\.vh",
            id="included-cell",
        ),
    ],
)
def test_upgrade_failure_changes_nothing(
    top_left_project: Path, bad_design: str, error: str
) -> None:
    user_design = top_left_project / "user_design"
    valid = user_design / "a_valid.v"
    valid.write_text(placed_design(["X0Y1.A"]))
    bad = user_design / "b_bad.v"
    bad.write_text(bad_design)
    (user_design / "cells.vh").write_text(
        '(* keep, BEL="X0Y1.B" *) FABULOUS_LC lc_i ();\n'
    )
    env_file = top_left_project / ".FABulous" / ".env"
    env_text = env_file.read_text()

    with pytest.raises(ProjectUpgradeError, match=error):
        upgrade_to_bottom_left_origin(top_left_project)

    assert valid.read_text() == placed_design(["X0Y1.A"])
    assert bad.read_text() == bad_design
    assert not list(user_design.glob("*.bak"))
    assert env_file.read_text() == env_text
