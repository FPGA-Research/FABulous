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

from loguru import logger

# --- Configuration ---
# File used as the source for test durations and updated after a successful run.
DURATIONS_FALLBACK_FILE = Path(".test_durations_fallback")
# Temporary working directory for the parallel run.
TEMP_RUN_DIR = Path(".pytest_local_run")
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


def run_pytest_group(
    group_index: int,
    total_groups: int,
    pytest_args: list[str],
    *,
    cache_dir: Path,
) -> tuple[int, int, str, str]:
    """Run one pytest-split group with isolated durations and cache files.

    Return the group index, exit code, stdout and stderr. Running from the
    repository root keeps `pyproject.toml` working identically to a direct
    `pytest` invocation, while per-group paths prevent workers from racing on
    `.test_durations` or `.pytest_cache`.
    """
    group_dir = TEMP_RUN_DIR / f"group_{group_index}"
    group_dir.mkdir(parents=True, exist_ok=True)
    durations_path = group_dir / DURATIONS_FILE
    pytest_cache_dir = group_dir / ".pytest_cache"

    if (TEMP_RUN_DIR / DURATIONS_FILE).exists():
        shutil.copy(TEMP_RUN_DIR / DURATIONS_FILE, durations_path)

    has_algo = any(
        arg == "--splitting-algorithm" or arg.startswith("--splitting-algorithm=")
        for arg in pytest_args
    )
    algo_args = [] if has_algo else ["--splitting-algorithm", "least_duration"]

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
        *algo_args,
        "--durations-path",
        str(durations_path),
        "--store-durations",
        "--clean-durations",
        "-o",
        f"cache_dir={pytest_cache_dir}",
        *pytest_args,
    ]

    logger.info(f"🚀 Starting Group {group_index}/{total_groups}...")
    logger.debug(f"Command: {' '.join(command)}")

    start_time = time.monotonic()
    env = os.environ.copy()
    existing_pythonpath = env.get("PYTHONPATH", "")
    # Prepend repo root if not already present.
    if str(REPO_ROOT) not in existing_pythonpath.split(os.pathsep):
        env["PYTHONPATH"] = (
            f"{REPO_ROOT}{os.pathsep}{existing_pythonpath}"
            if existing_pythonpath
            else str(REPO_ROOT)
        )
    env.setdefault("FABULOUS_TEST_CACHE_DIR", str(cache_dir))

    process = subprocess.run(
        command, capture_output=True, text=True, cwd=REPO_ROOT, env=env
    )
    duration = time.monotonic() - start_time

    # Handle the "no tests collected" case (exit code 5) as a success
    if process.returncode == 5:
        logger.success(
            f"✅ Group {group_index} finished in {duration:.2f}s (No tests collected)."
        )
        return group_index, 0, process.stdout, process.stderr
    if process.returncode == 0:
        logger.success(
            f"✅ Group {group_index} finished successfully in {duration:.2f}s."
        )
    else:
        logger.error(
            f"❌ Group {group_index} failed after {duration:.2f}s "
            f"(exit {process.returncode})."
        )

    return group_index, process.returncode, process.stdout, process.stderr


def _collect_partial_durations(group_indices: list[int]) -> dict[str, float]:
    """Read and merge per-group duration files in deterministic key order."""
    merged: dict[str, float] = {}
    for i in group_indices:
        partial = TEMP_RUN_DIR / f"group_{i}" / DURATIONS_FILE
        if not partial.is_file():
            continue
        try:
            with partial.open() as f:
                data = json.load(f)
            if isinstance(data, dict):
                merged.update(data)
        except (OSError, json.JSONDecodeError) as e:
            logger.warning(f"Could not parse {partial}: {e}")
    return dict(sorted(merged.items()))


def merge_and_update_durations(num_groups: int) -> None:
    """Merge per-group duration files and update fallback if test count increased."""
    logger.info("Merging test durations…")
    merged = _collect_partial_durations(list(range(1, num_groups + 1)))

    if not merged:
        logger.warning("No new durations found; fallback not updated.")
        return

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
    if forwarded and forwarded[0] == "--":
        forwarded = forwarded[1:]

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

    if TEMP_RUN_DIR.exists():
        shutil.rmtree(TEMP_RUN_DIR)
    TEMP_RUN_DIR.mkdir(parents=True)
    shared_cache_dir = (TEMP_RUN_DIR / "cache").resolve()
    shared_cache_dir.mkdir(parents=True, exist_ok=True)

    if DURATIONS_FALLBACK_FILE.exists():
        logger.info(f"Using '{DURATIONS_FALLBACK_FILE}' for test splitting.")
        shutil.copy(DURATIONS_FALLBACK_FILE, TEMP_RUN_DIR / DURATIONS_FILE)
    else:
        logger.warning(
            f"'{DURATIONS_FALLBACK_FILE}' not found. "
            "Tests will be split evenly by default."
        )

    failed_groups = []
    pytest_args = forwarded

    with ProcessPoolExecutor(max_workers=num_processes) as executor:
        futures = [
            executor.submit(
                run_pytest_group,
                i,
                num_processes,
                pytest_args,
                cache_dir=shared_cache_dir,
            )
            for i in range(1, num_processes + 1)
        ]

        for future in as_completed(futures):
            group_index, exit_code, stdout, stderr = future.result()
            if exit_code != 0:
                failed_groups.append(
                    {"index": group_index, "stdout": stdout, "stderr": stderr}
                )

    logger.info("=" * 50)
    logger.info("Run Summary")
    logger.info("=" * 50)

    if not failed_groups:
        logger.success("✅ All test groups passed!")
        merge_and_update_durations(num_processes)
        final_exit_code = 0
    else:
        logger.error(f"❌ {len(failed_groups)} test group(s) failed.")
        for failure in sorted(failed_groups, key=lambda x: x["index"]):
            logger.error(f"Failure in Group {failure['index']}")
            if failure["stdout"]:
                logger.warning("--- STDOUT ---")
                logger.info(f"\n{failure['stdout']}")
            if failure["stderr"]:
                logger.error("--- STDERR ---")
                logger.error(f"\n{failure['stderr']}")
            logger.info("-" * 20)
        final_exit_code = 1

    if TEMP_RUN_DIR.exists():
        shutil.rmtree(TEMP_RUN_DIR)
    logger.info(f"Cleaned up temporary directory: {TEMP_RUN_DIR}")

    sys.exit(final_exit_code)


if __name__ == "__main__":
    main()
