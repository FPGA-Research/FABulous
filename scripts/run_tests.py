#!/usr/bin/env python3
"""Split the pytest suite with pytest-split and run the groups in parallel."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import pytest
from loguru import logger

# --- Configuration ---
# File used as the source for test durations and updated after a successful run.
DURATIONS_FALLBACK_FILE = Path(".test_durations_fallback")
# Temporary working directory for the parallel run.
TEMP_RUN_DIR = Path(".pytest_local_run")
# One pytest log per group. Kept after the run, unlike TEMP_RUN_DIR.
LOG_DIR = Path("pytest_logs")
# Name of the durations file used by pytest-split.
DURATIONS_FILE = Path(".test_durations")

# Repository root (script lives in <root>/scripts)
REPO_ROOT = Path(__file__).resolve().parent.parent
TESTS_DIR = REPO_ROOT / "tests"


logger.remove()
logger.add(
    sys.stderr,
    colorize=True,
    format=(
        "<green>{time:HH:mm:ss}</green> | <level>{level: <7}</level> | "
        "<white>{message}</white>"
    ),
)


def pytest_environment() -> dict[str, str]:
    """Return the environment with the repository root first on ``PYTHONPATH``."""
    env = os.environ.copy()
    existing_pythonpath = env.get("PYTHONPATH", "")
    if str(REPO_ROOT) not in existing_pythonpath.split(os.pathsep):
        env["PYTHONPATH"] = (
            f"{REPO_ROOT}{os.pathsep}{existing_pythonpath}"
            if existing_pythonpath
            else str(REPO_ROOT)
        )
    return env


def download_reference_projects(pytest_args: list[str]) -> None:
    """Clone or update the reference projects once, before any group reads them.

    Collecting the reference tests runs their ``pytest_configure`` download with the
    forwarded options. Exits with status 1 when that collection fails.
    """
    command = [
        sys.executable,
        "-m",
        "pytest",
        str(TESTS_DIR / "reference_test"),
        "--collect-only",
        "--quiet",
        "--no-cov",
        *pytest_args,
    ]
    logger.info("Downloading reference projects…")
    process = subprocess.run(
        command,
        capture_output=True,
        text=True,
        cwd=TEMP_RUN_DIR,
        env=pytest_environment(),
    )
    if process.returncode not in (
        pytest.ExitCode.OK,
        pytest.ExitCode.NO_TESTS_COLLECTED,
    ):
        logger.error(
            f"Reference project download failed (exit {process.returncode}).\n"
            f"{process.stdout}\n{process.stderr}"
        )
        sys.exit(1)


def group_log(group_index: int) -> Path:
    """Return the log file of one group."""
    return LOG_DIR / f"group_{group_index}.log"


def run_pytest_group(
    group_index: int, total_groups: int, pytest_args: list[str]
) -> tuple[int, int]:
    """Run one pytest-split group in its own directory.

    Return the group index and exit code. The output goes to the group's log as it is
    written. The separate directory stops groups racing on the `.test_durations` file.
    """
    group_dir = TEMP_RUN_DIR / f"group_{group_index}"
    group_dir.mkdir(parents=True, exist_ok=True)

    # Copy the initial durations file to the group's directory
    if (TEMP_RUN_DIR / DURATIONS_FILE).exists():
        shutil.copy(TEMP_RUN_DIR / DURATIONS_FILE, group_dir / DURATIONS_FILE)

    # Use absolute tests path so collection works even when cwd is isolated temp dir.
    # `sys.executable` rather than `uv run`, which would pin the groups to `.venv/`
    # and bypass the store virtualenv when the wrapper is run in the Nix devshell.
    command = [
        sys.executable,
        "-m",
        "pytest",
        str(TESTS_DIR),
        "--splits",
        str(total_groups),
        "--group",
        str(group_index),
        "--store-durations",
        "--clean-durations",
        *pytest_args,
        "--no-download-projects",
    ]

    logger.info(f"🚀 Starting Group {group_index}/{total_groups}...")
    logger.debug(f"Command: {' '.join(command)}")

    start_time = time.monotonic()
    with group_log(group_index).open("w") as log:
        process = subprocess.run(
            command,
            stdout=log,
            stderr=subprocess.STDOUT,
            cwd=group_dir,
            env=pytest_environment()
            | {
                "COVERAGE_FILE": str(REPO_ROOT / f".coverage.group_{group_index}"),
                "PYTHONUNBUFFERED": "1",
            },
        )
    duration = time.monotonic() - start_time

    # Handle the "no tests collected" case (exit code 5) as a success
    if process.returncode == 5:
        logger.success(
            f"✅ Group {group_index} finished in {duration:.2f}s (No tests collected)."
        )
        return group_index, 0
    if process.returncode == 0:
        logger.success(
            f"✅ Group {group_index} finished successfully in {duration:.2f}s."
        )
    else:
        logger.error(
            f"❌ Group {group_index} failed after {duration:.2f}s "
            f"(exit {process.returncode})."
        )

    return group_index, process.returncode


def merge_and_update_durations(num_groups: int) -> None:
    """Merge per-group duration files and update fallback if test count increased."""
    logger.info("Merging test durations…")

    merged: dict[str, float] = {}
    for i in range(1, num_groups + 1):
        partial = TEMP_RUN_DIR / f"group_{i}" / DURATIONS_FILE
        if not partial.is_file():
            continue
        try:
            with partial.open() as f:
                data = json.load(f)
            if isinstance(data, dict):  # defensive
                merged.update(data)
        except (OSError, json.JSONDecodeError) as e:
            logger.warning(f"Could not parse {partial}: {e}")

    if not merged:
        logger.warning("No new durations found; fallback not updated.")
        return

    # Normalise ordering (stable output for diffs)
    merged = dict(sorted(merged.items()))

    existing_count = 0
    if DURATIONS_FALLBACK_FILE.is_file():
        try:
            with DURATIONS_FALLBACK_FILE.open() as f:
                current = json.load(f)
            if isinstance(current, dict):
                existing_count = len(current)
        except (OSError, json.JSONDecodeError) as e:
            logger.warning(
                "Existing fallback unreadable '{}' : {} (treating as empty).",
                DURATIONS_FALLBACK_FILE,
                e,
            )
            existing_count = 0

    new_count = len(merged)
    if new_count <= existing_count:
        logger.info(f"Skip update: new count {new_count} <= existing {existing_count}.")
        return
    try:
        with DURATIONS_FALLBACK_FILE.open("w") as f:
            json.dump(merged, f, indent=2)
        logger.success(
            f"Updated '{DURATIONS_FALLBACK_FILE}' with {new_count} durations "
            f"(was {existing_count})."
        )
    except OSError as e:
        logger.error(f"Failed writing fallback '{DURATIONS_FALLBACK_FILE}' : {e}")


def main() -> None:
    """Run the split test groups in parallel and exit 1 if any group fails."""
    parser = argparse.ArgumentParser(
        description=(
            "Run pytest in parallel locally, mimicking GitHub Actions parallel matrix."
        ),
        formatter_class=argparse.RawTextHelpFormatter,
    )
    parser.add_argument(
        "-p",
        "--parallel",
        default="4",
        help="Number of parallel processes to run. \n"
        "Use an integer (e.g., 8) or 'auto' to use all available CPU cores. \n"
        "Default: 4",
    )
    # We intentionally do NOT predeclare pytest arguments. Anything unknown
    # to this wrapper will be forwarded to pytest (so users can just write
    # `scripts/run_tests.py -p 8 -k foo --runslow -vv` without an explicit `--`).
    args, forwarded = parser.parse_known_args()

    # --- 1. Determine number of processes ---
    if args.parallel.lower() == "auto":
        num_processes = os.cpu_count() or 4
    elif args.parallel.isdecimal() and int(args.parallel) >= 1:
        num_processes = int(args.parallel)
    else:
        logger.error(
            "Error: --parallel must be a positive integer or 'auto'. "
            f"Got '{args.parallel}'",
        )
        sys.exit(1)

    logger.info(f"Starting parallel pytest run with {num_processes} processes.")

    # --- 2. Prepare environment ---
    if TEMP_RUN_DIR.exists():
        shutil.rmtree(TEMP_RUN_DIR)
    TEMP_RUN_DIR.mkdir(parents=True)
    if LOG_DIR.exists():
        shutil.rmtree(LOG_DIR)
    LOG_DIR.mkdir()

    if DURATIONS_FALLBACK_FILE.exists():
        logger.info(f"Using '{DURATIONS_FALLBACK_FILE}' for test splitting.")
        shutil.copy(DURATIONS_FALLBACK_FILE, TEMP_RUN_DIR / DURATIONS_FILE)
    else:
        logger.warning(
            f"'{DURATIONS_FALLBACK_FILE}' not found. "
            "Tests will be split evenly by default."
        )

    pytest_args = forwarded
    download_reference_projects(pytest_args)

    # --- 3. Run tests in parallel ---
    failed_groups: list[int] = []

    with ProcessPoolExecutor(max_workers=num_processes) as executor:
        futures = [
            executor.submit(run_pytest_group, i, num_processes, pytest_args)
            for i in range(1, num_processes + 1)
        ]

        for future in as_completed(futures):
            group_index, exit_code = future.result()
            if exit_code != 0:
                failed_groups.append(group_index)

    # --- 4. Report results ---
    logger.info("=" * 50)
    logger.info("Run Summary")
    logger.info("=" * 50)

    if not failed_groups:
        logger.success("✅ All test groups passed!")
        # --- 5. Merge durations only on success ---
        merge_and_update_durations(num_processes)
        final_exit_code = 0
    else:
        logger.error(f"❌ {len(failed_groups)} test group(s) failed.")
        for group_index in sorted(failed_groups):
            log = group_log(group_index)
            logger.error(f"Failure in Group {group_index} ({log})\n{log.read_text()}")
        final_exit_code = 1

    # --- 6. Cleanup ---
    if TEMP_RUN_DIR.exists():
        shutil.rmtree(TEMP_RUN_DIR)
    logger.info(f"Cleaned up temporary directory: {TEMP_RUN_DIR}")

    sys.exit(final_exit_code)


if __name__ == "__main__":
    main()
