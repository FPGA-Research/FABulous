"""Helper functions for FABulous reference testing.

This module contains utility functions for downloading reference projects, file
comparison, and other testing helpers.
"""

import difflib
import shutil
import subprocess
from pathlib import Path
from typing import Any, NamedTuple

import pytest
from loguru import logger

from fabulous.fabric_definition.define import HDLType
from fabulous.fabulous_repl.fabulous_repl import FABulousREPL
from fabulous.fabulous_repl.helper import setup_logger
from fabulous.fabulous_settings import init_context
from tests.conftest import normalize, run_cmd, use_core_only_plugins


class FileDifference(NamedTuple):
    """Represents a difference found between files."""

    file_path: str
    difference_type: str  # "missing", "extra", "modified"
    details: dict[str, Any]


def _placement_estimate_lines(
    current_lines: list[str], reference_lines: list[str], reference_bels: Path
) -> tuple[list[str], list[str]]:
    """Align timing blocks by cell type and omit unused reference blocks.

    Parameters
    ----------
    current_lines : list[str]
        Lines of the generated placement estimate.
    reference_lines : list[str]
        Lines of the historical placement estimate.
    reference_bels : Path
        The BEL inventory of the reference fabric.

    Returns
    -------
    tuple[list[str], list[str]]
        Generated and reference lines ordered by timing block.
    """
    placed_types = {
        line.split(",", 4)[3]
        for line in reference_bels.read_text(encoding="utf-8").splitlines()
        if line.startswith("BelBegin,")
    }
    marker = "BelBegin,"
    current_header, *current_blocks = "".join(current_lines).split(marker)
    reference_header, *reference_blocks = "".join(reference_lines).split(marker)
    # Historical estimates included timing for cell types absent from the fabric.
    reference_blocks = [
        block for block in reference_blocks if block.splitlines()[0] in placed_types
    ]
    return (
        marker.join([current_header, *sorted(current_blocks)]).splitlines(
            keepends=True
        ),
        marker.join([reference_header, *sorted(reference_blocks)]).splitlines(
            keepends=True
        ),
    )


def compare_files_with_diff(
    current_file: Path, reference_file: Path
) -> list[str] | None:
    """Compare two files and return unified diff if they differ.

    Parameters
    ----------
    current_file : Path
        Path to the current (output) file.
    reference_file : Path
        Path to the reference (expected) file.

    Returns
    -------
    list[str] | None
        None if files are identical, list of diff lines if different.
    """
    try:
        with current_file.open("r", encoding="utf-8", errors="replace") as f:
            current_lines = f.readlines()
    except Exception:  # noqa: BLE001
        current_lines = []

    try:
        with reference_file.open("r", encoding="utf-8", errors="replace") as f:
            reference_lines = f.readlines()
    except Exception:  # noqa: BLE001
        reference_lines = []

    if current_lines == reference_lines:
        return None

    reference_bels = reference_file.with_name("bel.v2.txt")
    if current_file.name == "placement_estimate.txt" and reference_bels.is_file():
        current_lines, reference_lines = _placement_estimate_lines(
            current_lines, reference_lines, reference_bels
        )

    # Generate unified diff
    diff = difflib.unified_diff(
        reference_lines,
        current_lines,
        fromfile=f"reference/{reference_file.name}",
        tofile=f"current/{current_file.name}",
        n=3,
    )

    diff_lines = list(diff)
    return diff_lines or None


def compare_directories(
    current_dir: Path,
    reference_dir: Path,
    file_patterns: list[str],
    exclude_patterns: list[str] | None = None,
) -> list[FileDifference]:
    """Compare files in two directories using simple pattern matching."""
    differences = []

    # Find all matching files
    current_files = set()
    reference_files = set()

    for pattern in file_patterns:
        current_files.update(current_dir.rglob(pattern))
        reference_files.update(reference_dir.rglob(pattern))

    # Filter out excluded files
    if exclude_patterns:
        excluded_current = set()
        excluded_reference = set()

        for pattern in exclude_patterns:
            excluded_current.update(current_dir.rglob(pattern))
            excluded_reference.update(reference_dir.rglob(pattern))

        current_files -= excluded_current
        reference_files -= excluded_reference

    # Create relative path mappings
    current_rel_map = {str(f.relative_to(current_dir)): f for f in current_files}

    reference_rel_map = {str(f.relative_to(reference_dir)): f for f in reference_files}

    # Compare all files
    all_rel_paths = set(current_rel_map.keys()) | set(reference_rel_map.keys())

    for rel_path in sorted(all_rel_paths):
        current_file = current_rel_map.get(rel_path)
        reference_file = reference_rel_map.get(rel_path)

        if not current_file:
            # File missing in current
            differences.append(
                FileDifference(
                    file_path=rel_path,
                    difference_type="missing",
                    details={
                        "message": "File exists in reference but missing in current"
                    },
                )
            )

        elif not reference_file:
            # Extra file in current
            differences.append(
                FileDifference(
                    file_path=rel_path,
                    difference_type="extra",
                    details={"message": "File exists in current but not in reference"},
                )
            )

        else:
            # Compare file contents
            diff_result = compare_files_with_diff(current_file, reference_file)
            if diff_result:
                differences.append(
                    FileDifference(
                        file_path=rel_path,
                        difference_type="modified",
                        details={
                            "diff": diff_result,
                            "total_diff_lines": len(diff_result),
                        },
                    )
                )

    return differences


def format_file_differences_report(
    differences: list[FileDifference],
    verbose: bool = False,
    current_dir: Path | None = None,
    reference_dir: Path | None = None,
) -> str:
    """Format file differences into a readable report with git-style diffs."""
    if not differences:
        return "No differences found."

    lines = [f"Found {len(differences)} file differences:"]
    lines.append("")

    # Group by difference type
    by_type = {}
    for diff in differences:
        diff_type = diff.difference_type
        if diff_type not in by_type:
            by_type[diff_type] = []
        by_type[diff_type].append(diff)

    # Report each type
    for diff_type, diff_list in by_type.items():
        lines.append(f"{diff_type.upper()} FILES ({len(diff_list)}):")

        # Determine how many files to show
        max_files = len(diff_list) if verbose else 5

        for diff in diff_list[:max_files]:
            lines.append(f"  {diff.file_path}")

            # Show full paths and status in verbose mode if directories are provided
            if verbose and current_dir and reference_dir:
                current_full_path = current_dir / diff.file_path
                reference_full_path = reference_dir / diff.file_path

                if diff.difference_type == "missing":
                    lines.append(f"    Reference (exists): {reference_full_path}")
                    lines.append(f"    Current (missing):   {current_full_path}")
                elif diff.difference_type == "extra":
                    lines.append(f"    Reference (missing): {reference_full_path}")
                    lines.append(f"    Current (exists):   {current_full_path}")
                else:  # modified
                    lines.append(f"    Reference: {reference_full_path}")
                    lines.append(f"    Current:   {current_full_path}")

            if diff.difference_type == "modified" and "diff" in diff.details:
                total_lines = diff.details.get("total_diff_lines", 0)
                lines.append(f"    ({total_lines} lines changed)")

                # Show the actual diff
                diff_lines = diff.details["diff"]

                # determine how many lines to show
                max_diff_lines = len(diff_lines) if verbose else 20

                for i, line in enumerate(diff_lines):
                    if not verbose and i >= max_diff_lines:
                        break
                    lines.append(f"    {line.rstrip()}")

                if not verbose and len(diff_lines) > max_diff_lines:
                    lines.append(
                        f"    ... ({len(diff_lines) - max_diff_lines} more lines)"
                    )
                lines.append("")

        if not verbose and len(diff_list) > max_files:
            lines.append(f"  ... and {len(diff_list) - max_files} more files")
        lines.append("")

    return "\n".join(lines)


def run_fabulous_commands_with_logging(
    project_path: Path,
    language: HDLType,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    commands: list[str] | None = None,
    skip_on_fail: bool = False,
) -> tuple[FABulousREPL, dict[str, Any]]:
    """Run standard FABulous commands using existing test patterns.

    Parameters
    ----------
    project_path : Path
        Path to the project directory to run commands in.
    language : HDLType
        Language type for FABulous CLI ("verilog" or "vhdl").
    caplog : pytest.LogCaptureFixture
        Pytest log capture fixture for collecting log output.
    monkeypatch : pytest.MonkeyPatch
        Pytest monkeypatch fixture for environment management.
    commands : list[str] | None
        Optional list of commands to run. If None, runs standard sequence.
    skip_on_fail : bool
        Whether to skip remaining commands if one fails.

    Returns
    -------
    cli : FABulousREPL
        The FABulous CLI instance with executed commands.
    execution_info : dict[str, Any]
        Contains:
        - commands_run: List of successfully executed commands
        - commands_failed: List of commands that failed
        - commands_not_executed: List of commands skipped due to failures
        - errors: List of error messages collected from logs
        - warnings: List of warning messages collected from logs
    """
    setup_logger(0, False)

    monkeypatch.setenv("FAB_PROJ_DIR", str(project_path))
    monkeypatch.setenv("FAB_PROJ_LANG", language.upper())
    init_context(project_path)
    use_core_only_plugins(monkeypatch)
    cli = FABulousREPL(
        language,
        force=False,
        interactive=False,
        verbose=False,
        debug=True,
    )

    if not commands:
        # Standard FABulous command sequence
        commands = [
            "load_fabric",
            # run_fab commands:
            "gen_io_fabric",
            "gen_fabric",
            "gen_bitStream_spec",
            "gen_top_wrapper",
            "gen_routing_model",
            "gen_geometry",
        ]

    execution_info = {
        "commands_run": [],
        "commands_failed": [],
        "commands_not_executed": [],
        "errors": [],
        "warnings": [],
    }

    for cmd in commands:
        fail = False
        try:
            logger.info(f"Running command: {cmd}")
            # Reuse the run_cmd function from CLI tests
            run_cmd(cli, cmd)

            # check for errors and warnings in logs
            log_lines = normalize(caplog.text)

            execution_info["warnings"] += [
                line for line in log_lines if "WARNING" in line
            ]
            if errors := [line for line in log_lines if "ERROR" in line]:
                execution_info["commands_failed"].append(cmd)
                execution_info["errors"] += errors
                fail = True

            caplog.clear()  # Clear for next command

            execution_info["commands_run"].append(cmd)

        except Exception as e:  # noqa: BLE001
            execution_info["commands_failed"].append(cmd)
            execution_info["errors"].append(f"Command '{cmd}' failed: {str(e)}")
            logger.error(f"Command '{cmd}' failed: {e}")
            fail = True

        if skip_on_fail and fail:
            # skip remaining commands on failure
            execution_info["commands_not_executed"] = commands[
                commands.index(cmd) + 1 :
            ]
            break

    return cli, execution_info


def run_shell_commands(
    project_path: Path,
    shell_commands: list[dict[str, str]],
    stop_on_failure: bool = True,
) -> list[dict[str, str]]:
    """Run shell commands in the project directory.

    Parameters
    ----------
    project_path : Path
        Base path for the project.
    shell_commands : list[dict[str, str]]
        List of command dicts. Each dict has:
          - cmd: str — the shell command to run
          - cwd: str | None — subdirectory relative to project_path
            (default: project root)
          - required_tools: list[str] | None — tools to check via PATH before running
    stop_on_failure : bool
        Stop executing further commands after the first failure (default: True).

    Returns
    -------
    list[dict[str, str]]
        List of failed command dicts with added "error" and "output" keys.
    """
    failures = []
    for cmd_spec in shell_commands:
        cmd = cmd_spec["cmd"]
        cwd_rel = cmd_spec.get("cwd")
        required_tools = cmd_spec.get("required_tools") or []

        for tool in required_tools:
            if not shutil.which(tool):
                pytest.skip(f"{tool!r} not found on PATH, skipping shell commands")

        cwd = project_path / cwd_rel if cwd_rel else project_path
        logger.info(f"Running shell command: {cmd} (cwd={cwd})")

        result = subprocess.run(
            cmd,
            shell=True,
            capture_output=True,
            text=True,
            cwd=cwd,
        )

        if result.stdout:
            logger.opt(ansi=False).debug(f"stdout:\n{result.stdout}")
        if result.stderr:
            logger.opt(ansi=False).debug(f"stderr:\n{result.stderr}")

        if result.returncode != 0:
            logger.error(f"Shell command failed (rc={result.returncode}): {cmd}")
            logger.opt(ansi=False).error(f"stderr: {result.stderr}")
            failures.append(
                {
                    **cmd_spec,
                    "error": f"returncode={result.returncode}",
                    "output": result.stderr or result.stdout,
                }
            )
            if stop_on_failure:
                break

    return failures


def generate_project(
    project_path: Path,
    language: HDLType,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    pre_fab_commands: list[dict[str, str]] | None,
    fab_commands: list[str] | None,
) -> FABulousREPL:
    """Run the pre-fab shell commands, then the FABulous commands, in a project.

    Parameters
    ----------
    project_path : Path
        Copy of the reference project to generate into.
    language : HDLType
        Language type for FABulous CLI ("verilog" or "vhdl").
    caplog : pytest.LogCaptureFixture
        Pytest log capture fixture for collecting log output.
    monkeypatch : pytest.MonkeyPatch
        Pytest monkeypatch fixture for environment management.
    pre_fab_commands : list[dict[str, str]] | None
        Shell commands to run first, as for `run_shell_commands`.
    fab_commands : list[str] | None
        FABulous commands, or `None` for the standard sequence.

    Returns
    -------
    FABulousREPL
        The CLI that ran the commands, holding any fabric they loaded.
    """
    if pre_fab_commands:
        pre_failures = run_shell_commands(project_path, pre_fab_commands)
        assert not pre_failures, (
            f"pre_fab_commands failed for {project_path.name}: "
            + "\n".join(
                f"  {f['cmd']}: {f['error']}\n{f['output']}" for f in pre_failures
            )
        )

    cli, execution_info = run_fabulous_commands_with_logging(
        project_path, language, caplog, monkeypatch, commands=fab_commands
    )
    assert not execution_info["commands_failed"], (
        f"Commands failed for {project_path.name}: "
        f"{execution_info['commands_failed']}"
        f"\nErrors: {execution_info['errors']}"
    )
    return cli
