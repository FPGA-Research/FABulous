"""Test suite for running FABulous on reference projects with difference checking.

This module tests FABulous against reference projects defined in a config file,
supporting both "run" mode (error checking) and "diff" mode (regression testing).
"""

import shutil
from pathlib import Path
from typing import Literal, NamedTuple

import pytest
import yaml
from loguru import logger

from fabulous.fabric_definition.define import HDLType
from fabulous.fabulous_repl.helper import update_project_version
from fabulous.fabulous_settings import init_context
from tests.reference_test.helpers import (
    compare_directories,
    format_file_differences_report,
    generate_project,
    run_shell_commands,
)

HIGH_MEMORY_PROJECTS = frozenset(
    {
        "diff_2.2.0.post_upgrade_vhdl_reference_sim",
        "diff_2.2_dsp_top_vhdl_reference_sim",
    }
)


class ReferenceProject(NamedTuple):
    """Configuration for a reference project test."""

    name: str
    path: Path
    language: HDLType
    test_mode: Literal["run", "diff"]
    upgrade: bool = False
    description: str = ""
    expected_outputs: list[str] | None = None
    include_patterns: list[str] | None = None
    exclude_patterns: list[str] | None = None
    fab_commands: list[str] | None = None
    pre_fab_commands: list[dict[str, str]] | None = None
    post_fab_commands: list[dict[str, str]] | None = None
    cleanup_commands: list[dict[str, str]] | None = None
    skip_reason: str | None = None
    rtl_equivalence: bool = False


def load_reference_projects_config(config_path: Path) -> list[ReferenceProject]:
    """Load reference projects configuration from YAML file."""
    if not config_path.exists():
        raise FileNotFoundError(f"Config file not found: {config_path}")

    with config_path.open("r") as f:
        config_data = yaml.safe_load(f)

    projects = []
    for project_data in config_data.get("reference_projects", []):
        if Path(project_data["path"]).is_absolute():
            path = Path(project_data["path"])
        else:
            path = config_path.parent / project_data["path"]
        try:
            project = ReferenceProject(
                name=project_data["name"],
                path=path.resolve(),
                language=HDLType(project_data["language"]),
                test_mode=project_data["test_mode"],
                upgrade=project_data.get("upgrade", False),
                description=project_data.get("description", ""),
                expected_outputs=project_data.get("expected_outputs"),
                include_patterns=project_data.get("include_patterns"),
                exclude_patterns=project_data.get("exclude_patterns"),
                fab_commands=project_data.get("fab_commands"),
                pre_fab_commands=project_data.get("pre_fab_commands"),
                post_fab_commands=project_data.get("post_fab_commands"),
                cleanup_commands=project_data.get("cleanup_commands"),
                skip_reason=project_data.get("skip_reason"),
                rtl_equivalence=project_data.get("rtl_equivalence", False),
            )
            projects.append(project)
        except KeyError as e:
            logger.warning(f"Invalid project config, missing key {e}: {project_data}")
        except Exception as e:  # noqa: BLE001
            logger.warning(f"Failed to load project config: {e}")

    return projects


def pytest_generate_tests(metafunc: pytest.Metafunc) -> None:
    """Generate test parameters dynamically based on config."""
    if "ref_project" in metafunc.fixturenames:
        # Need to import _session_config here to avoid uninitialized/circular import
        from tests.reference_test.conftest import _session_config

        if _session_config.projects_conf is None:
            raise RuntimeError(
                "Session config not initialized. This should be set in "
                "pytest_configure."
            )

        config_path = _session_config.projects_conf

        assert config_path.exists(), f"Config file not found: {config_path}"

        projects = load_reference_projects_config(config_path)

        # Filter out skipped projects
        active_projects = [p for p in projects if p.skip_reason is None]

        assert active_projects, "No active reference projects found in config."
        missing = HIGH_MEMORY_PROJECTS - {p.name for p in projects}
        assert not missing, (
            f"HIGH_MEMORY_PROJECTS names {sorted(missing)}, which {config_path} does "
            "not define. Update HIGH_MEMORY_PROJECTS to match the config."
        )

        metafunc.parametrize(
            "ref_project",
            [
                pytest.param(
                    project,
                    id=project.name,
                    marks=[pytest.mark.high_memory]
                    if project.name in HIGH_MEMORY_PROJECTS
                    else [],
                )
                for project in active_projects
            ],
        )
    else:
        raise RuntimeError("No 'project' fixture found in test function.")


def test_reference_project_execution(
    ref_project: ReferenceProject,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test execution of reference projects with run or diff mode."""
    assert ref_project.path.exists(), (
        f"Reference project path does not exist: {ref_project.path}"
    )

    # Copy project to temporary location
    project_name = ref_project.path.name
    test_project_path = tmp_path / project_name
    if ref_project.path.is_dir():
        shutil.copytree(ref_project.path, test_project_path, symlinks=True)
    else:
        raise ValueError(
            f"Reference project path is not a directory: {ref_project.path}"
        )

    try:
        if ref_project.upgrade:
            monkeypatch.setenv("FAB_PROJ_DIR", str(test_project_path))
            monkeypatch.setenv("FAB_PROJ_LANG", ref_project.language.upper())
            init_context(test_project_path)
            assert update_project_version(test_project_path), (
                f"update-project-version failed for {ref_project.name}"
            )

        generate_project(
            test_project_path,
            ref_project.language,
            caplog,
            monkeypatch,
            pre_fab_commands=ref_project.pre_fab_commands,
            fab_commands=ref_project.fab_commands,
        )

        # Verify expected outputs exist if specified
        if ref_project.expected_outputs:
            for expected_file in ref_project.expected_outputs:
                file_path = test_project_path / expected_file
                assert file_path.exists(), (
                    f"Expected output file missing: {expected_file}"
                )
                assert file_path.stat().st_size > 0, (
                    f"Expected output file is empty: {expected_file}"
                )

        # Run optional post-fab shell commands (synthesis, P&R, simulation, etc.)
        if ref_project.post_fab_commands:
            post_failures = run_shell_commands(
                test_project_path, ref_project.post_fab_commands
            )
            assert not post_failures, (
                f"post_fab_commands failed for {ref_project.name}: "
                + "\n".join(
                    f"  {f['cmd']}: {f['error']}\n{f['output']}" for f in post_failures
                )
            )

        # For "run" mode, just check for errors and expected outputs
        if ref_project.test_mode == "run":
            logger.info(
                f"✓ Project {ref_project.name} executed successfully in 'run' mode"
            )

        # For "diff" mode, perform simple comparison
        if ref_project.test_mode == "diff":
            # Compare files
            # Determine file patterns based on project configuration or language
            if ref_project.include_patterns:
                logger.info("Using defined include patterns:")
                include_patterns = ref_project.include_patterns
            else:
                logger.info("Using default include patterns for:")
                if ref_project.rtl_equivalence:
                    # `rtl_equivalence_test.py` checks the RTL instead.
                    include_patterns = []
                elif ref_project.language == HDLType.VERILOG:
                    include_patterns = ["*.v", "*.sv"]
                else:
                    include_patterns = ["*.vhd", "*.vhdl"]
                include_patterns += ["*.csv", "*.list", "*txt", "*.bin"]
            logger.info(f"  Patterns: {include_patterns}")

            cmp_diff = compare_directories(
                ref_project.path,
                test_project_path,
                include_patterns,
                exclude_patterns=ref_project.exclude_patterns,
            )

            if cmp_diff:
                # Need to import _session_config here to avoid
                # uninialized/circular import
                from tests.reference_test.conftest import _session_config

                diff_report = format_file_differences_report(
                    cmp_diff,
                    verbose=_session_config.verbose,
                    current_dir=test_project_path,
                    reference_dir=ref_project.path,
                )
                pytest.fail(
                    f"Compare project differences in {ref_project.name}:\n{diff_report}"
                )

            logger.info(
                f"✓ Project {ref_project.name} passed regression testing in 'diff' mode"
            )

    finally:
        # Always run cleanup commands, even if earlier steps failed
        if ref_project.cleanup_commands:
            run_shell_commands(
                test_project_path,
                ref_project.cleanup_commands,
                stop_on_failure=False,
            )
