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
    coverage_prefix: Path | None = None,
) -> tuple[int, int, str, str]:
    """Run one pytest-split group with isolated durations and cache files.

    Return the group index, exit code, stdout and stderr. Running from the
    repository root keeps `pyproject.toml` and relative coverage config working
    identically to a direct `pytest` invocation, while per-group paths prevent
    workers from racing on `.test_durations`, `.pytest_cache`, or `.coverage`.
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
    if coverage_prefix is not None:
        env["COVERAGE_FILE"] = f"{coverage_prefix}.{group_index}"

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


def merge_and_update_durations(
    group_indices: list[int], durations_out: Path | None = None
) -> None:
    """Merge per-group duration files into `durations_out` or the fallback file."""
    logger.info("Merging test durations…")
    merged = _collect_partial_durations(group_indices)

    if durations_out is not None:
        durations_out.parent.mkdir(parents=True, exist_ok=True)
        with durations_out.open("w") as f:
            json.dump(merged, f, indent=2)
        logger.success(f"Wrote {len(merged)} merged durations to '{durations_out}'.")
        return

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
    parser.add_argument(
        "--total-splits",
        type=int,
        default=None,
        help="Total pytest-split groups (defaults to --parallel). Use with "
        "--group-start/--group-end to run a slice of a larger split in CI.",
    )
    parser.add_argument(
        "--group-start",
        type=int,
        default=1,
        help="First 1-based group index to run (default: 1).",
    )
    parser.add_argument(
        "--group-end",
        type=int,
        default=None,
        help="Last 1-based group index to run, inclusive (defaults to --total-splits).",
    )
    parser.add_argument(
        "--group-stride",
        type=int,
        default=1,
        help="Step between group indices (default: 1). Use with --group-start "
        "and --group-end to stripe least_duration groups across runners.",
    )
    parser.add_argument(
        "--durations-in",
        type=Path,
        default=None,
        help=(
            "Input durations JSON for pytest-split "
            "(defaults to .test_durations_fallback)."
        ),
    )
    parser.add_argument(
        "--durations-out",
        type=Path,
        default=None,
        help="Write merged partial durations for the executed groups to this path.",
    )
    parser.add_argument(
        "--coverage-prefix",
        type=Path,
        default=None,
        help="Set COVERAGE_FILE=<prefix>.<group> per worker for parallel coverage.",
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

    total_splits = args.total_splits if args.total_splits is not None else num_processes
    group_start = args.group_start
    group_end = args.group_end if args.group_end is not None else total_splits
    group_stride = args.group_stride
    if group_stride < 1 or not (1 <= group_start <= group_end <= total_splits):
        logger.error(
            f"Invalid group range {group_start}..{group_end} (stride {group_stride}) "
            f"for --total-splits {total_splits}."
        )
        sys.exit(1)

    group_indices = list(range(group_start, group_end + 1, group_stride))
    max_workers = min(num_processes, len(group_indices))
    logger.info(
        f"Starting parallel pytest run: "
        f"groups {group_indices} / {total_splits} "
        f"with {max_workers} worker(s)."
    )

    if TEMP_RUN_DIR.exists():
        shutil.rmtree(TEMP_RUN_DIR)
    TEMP_RUN_DIR.mkdir(parents=True)
    shared_cache_dir = (TEMP_RUN_DIR / "cache").resolve()
    shared_cache_dir.mkdir(parents=True, exist_ok=True)

    durations_in = (
        args.durations_in if args.durations_in is not None else DURATIONS_FALLBACK_FILE
    )
    if durations_in.exists():
        logger.info(f"Using '{durations_in}' for test splitting.")
        shutil.copy(durations_in, TEMP_RUN_DIR / DURATIONS_FILE)
    else:
        logger.warning(
            f"'{durations_in}' not found. Tests will be split evenly by default."
        )

    coverage_prefix = (
        args.coverage_prefix.resolve() if args.coverage_prefix is not None else None
    )

    failed_groups = []
    pytest_args = forwarded

    with ProcessPoolExecutor(max_workers=max_workers) as executor:
        futures = [
            executor.submit(
                run_pytest_group,
                i,
                total_splits,
                pytest_args,
                cache_dir=shared_cache_dir,
                coverage_prefix=coverage_prefix,
            )
            for i in group_indices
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
        merge_and_update_durations(group_indices, durations_out=args.durations_out)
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
        if args.durations_out is not None:
            merge_and_update_durations(group_indices, durations_out=args.durations_out)
        final_exit_code = 1

    if TEMP_RUN_DIR.exists():
        shutil.rmtree(TEMP_RUN_DIR)
    logger.info(f"Cleaned up temporary directory: {TEMP_RUN_DIR}")

    sys.exit(final_exit_code)


if __name__ == "__main__":
    main()
