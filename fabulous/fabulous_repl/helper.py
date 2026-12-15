"""Helper functions and utilities for the FABulous REPL.

This module provides various utility functions for the FABulous command-line interface,
including project creation, file operations, logging setup, external application
management, and OSS CAD Suite installation. It serves as a collection of common
functionalities used throughout the REPL components.
"""

import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
from collections.abc import Callable
from importlib import resources
from importlib.metadata import version
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import requests
from dotenv import get_key, set_key
from loguru import logger
from packaging.version import Version
from pick import pick

from fabulous.custom_exception import (
    CommandError,
    EnvironmentNotSetError,
    PipelineCommandError,
    PluginError,
    ProjectUpgradeError,
)
from fabulous.fabric_definition.define import HDLType
from fabulous.fabulous_repl.project_upgrade import upgrade_to_yosys_library
from fabulous.fabulous_settings import add_var_to_global_env

if TYPE_CHECKING:
    from loguru import Record

    from fabulous.fabulous_repl.fabulous_repl import FABulousREPL
    from fabulous.fabulous_settings import GlobalSettings

MAX_BITBYTES = 16384
REQUEST_TIMEOUT_S = 60
# Angle brackets would be read as loguru colour tags when logged.
PRE_2_PROJECT_MIGRATION = (
    "Create a new project with `FABulous create-project NEW_PROJECT_DIR -w verilog` "
    "(or `-w vhdl`), then copy `fabric.csv`, `Tile/` and `user_design/` from the old "
    "project into it."
)

# Yosys master broke FABulous; pin the OSS-CAD-Suite install to a known-good
# release. Set to None to track the latest nightly again.
OSS_CAD_SUITE_VERSION: str | None = "2026-06-29"


def setup_logger(verbosity: int, debug: bool, log_file: Path = Path()) -> None:
    """Set up the loguru logger with custom formatting based on verbosity level.

    Parameters
    ----------
    verbosity : int
        The verbosity level for logging. Higher values provide more detailed output.
        0: Basic level and message only
        1+: Includes timestamp, module name, function, line number
    debug : bool
        If True, sets log level to `DEBUG`, otherwise sets to `INFO`.
    log_file : Path
        Path to log file. If provided, a second sink writes the same records to that
        file. Default is `Path()`, which adds no file sink.

    Notes
    -----
    This function removes any existing loggers and sets up a new one with custom
    formatting. The format includes color coding and adjusts based on verbosity level.
    When `FABULOUS_TESTING` environment variable is set, uses simplified formatting.
    """
    # Remove the default logger to avoid duplicate logs
    logger.remove()

    # Define a custom formatting function that has access to 'verbosity'
    def custom_format_function(record: "Record") -> str:
        """Format log record with custom formatting.

        Parameters
        ----------
        record : Record
            Loguru record object to format

        Returns
        -------
        str
            Loguru format template that references record fields by key, so
            braces and markup tags inside the message are printed verbatim.
        """
        if os.getenv("FABULOUS_TESTING", None):
            return "{level}: {message}\n"

        level = "<level>{level}</level> | "
        time = "<cyan>[{time:DD-MM-YYYY HH:mm:ss}]</cyan> | "
        location = (
            "<green>[{name}</green>:<green>{function}</green>:<green>{line}</green>"
        )
        msg = "<level>{message}</level>"
        exc = ""
        if record["exception"] and record["exception"].type:
            # Loguru replaces `exception` with the formatted traceback string
            # before filling the template, so `{exception.type}` cannot be
            # referenced there. A class name has no braces or markup tags,
            # so interpolating it is safe.
            exc_name = record["exception"].type.__name__
            exc = f"<bg red><white>{exc_name}</white></bg red> | "

        if verbosity >= 1:
            return f"{level}{time}{location} - {exc}{msg}\n"
        return f"{level}{exc}{msg}\n"

    # Determine the log level for the sink
    log_level_to_set = "DEBUG" if debug else "INFO"

    # colorize is left to loguru, which resolves the markup to escape codes only
    # when the sink is a tty, so a redirected stdout and the log file stay plain.
    logger.add(
        sys.stdout, format=custom_format_function, level=log_level_to_set, catch=False
    )

    if log_file != Path():
        logger.add(
            log_file, format=custom_format_function, level=log_level_to_set, catch=False
        )


def create_project(project_dir: Path, lang: HDLType = HDLType.VERILOG) -> None:
    """Create a FABulous project containing all required files.

    **This function will overwrite existing files in the target directory.**

    Copies the common files and the appropriate project template.
    Replaces the `{HDL_SUFFIX}` placeholder in all tile csv files with the appropriate
    file extension.
    Creates a `.FABulous` directory in the project. Also creates a `.env` file in the
    project directory with the project settings.

    File structure as follows:
        FABulous_project_template --> project_dir/
        fabic_cad/synth --> project_dir/Test/synth

    Parameters
    ----------
    project_dir : Path
        Directory where the project will be created.
    lang : HDLType
        The language of project to create ("verilog" or "vhdl"), by default "verilog".

    Raises
    ------
    FileNotFoundError
        If the template files cannot be found in the package resources.
    ValueError
        If an unsupported language is specified.
    """
    project_dir = project_dir.resolve()
    logger.info(f"Creating project at {project_dir}")

    if lang not in ["verilog", "vhdl"]:
        raise ValueError(f"Unsupported language: {lang!s}")

    # Copy the project template using importlib.resources
    try:
        common_template_ref = (
            resources.files("fabulous.fabric_files")
            / "FABulous_project_template_common"
        )
        lang_template_ref = (
            resources.files("fabulous.fabric_files")
            / f"FABulous_project_template_{lang!s}"
        )

        # Check if templates exist
        if not common_template_ref.is_dir():
            raise FileNotFoundError("Common template not found in package resources")
        if not lang_template_ref.is_dir():
            raise FileNotFoundError(
                f"Language template ({lang!s}) not found in package resources"
            )

    except (ImportError, AttributeError) as e:
        raise FileNotFoundError(
            f"Unable to access fabric templates from package: {e}"
        ) from e

    project_dir.mkdir(parents=True, exist_ok=True)
    (project_dir / ".FABulous").mkdir(parents=True, exist_ok=True)

    def _copy_template_safely(template_ref: Traversable, target_dir: Path) -> None:
        """Copy a packaged template into `target_dir` with writable permissions."""
        with resources.as_file(template_ref) as template_src:
            shutil.copytree(template_src, target_dir, dirs_exist_ok=True)
        target_dir.chmod(0o755)
        for path in target_dir.rglob("*"):
            path.chmod(0o755 if path.is_dir() else 0o644)

    # Copy common template first
    _copy_template_safely(common_template_ref, project_dir)

    # Copy language-specific template (may overwrite some common files)
    _copy_template_safely(lang_template_ref, project_dir)

    # Replace {HDL_SUFFIX} placeholder in all tile csv files
    new_suffix = "v" if lang == HDLType.VERILOG else HDLType.VHDL
    for file_path in project_dir.rglob("*.csv"):
        content = file_path.read_text()
        new_content = re.sub(r"\{HDL_SUFFIX\}", new_suffix, content)
        file_path.write_text(new_content, encoding="utf-8", newline="\n")

    env_file = project_dir / ".FABulous" / ".env"
    set_key(env_file, "FAB_PROJ_LANG", str(lang))
    set_key(env_file, "FAB_PROJ_VERSION", version("FABulous-FPGA"))
    set_key(env_file, "FAB_PROJ_VERSION_CREATED", version("FABulous-FPGA"))
    set_key(
        env_file,
        "FAB_MODELS_PACK",
        str(Path("..") / "Fabric" / f"models_pack.{new_suffix}"),
    )

    set_key(env_file, "FAB_PDK", "ihp-sg13g2")

    logger.info(
        f"New FABulous project created in {project_dir} with {lang!s} language."
    )


def _resolve_task_binary() -> Path:
    """Locate the `task` (go-task) binary shipped with FABulous.

    Returns
    -------
    Path
        Path to the `task` executable.

    Raises
    ------
    EnvironmentNotSetError
        If the `task` binary can be found neither next to the running
        interpreter nor on ``PATH``.
    """
    # go-task-bin drops `task` into the environment's script directory, which is
    # not on PATH when FABulous is installed with `uv tool install`, so look
    # beside the interpreter before falling back to PATH.
    script_dir = Path(sys.executable).parent
    local = shutil.which("task", path=str(script_dir))
    if local:
        return Path(local)

    on_path = shutil.which("task")
    if on_path is None:
        raise EnvironmentNotSetError(
            "The 'task' command (go-task) was found neither in the Python "
            f"environment ({script_dir}) nor on PATH. It ships with FABulous "
            "through the go-task-bin dependency, so reinstall FABulous."
        )
    return Path(on_path)


def run_task(
    task_name: str,
    task_dir: Path,
    task_vars: dict[str, str] | None = None,
    verbose: bool = False,
    taskfile: str | None = None,
) -> None:
    """Run a Taskfile task using the `task` CLI.

    Parameters
    ----------
    task_name : str
        Name of the task to run (e.g. `"run-simulation"`).
    task_dir : Path
        Directory containing the Taskfile.
    task_vars : dict[str, str] | None
        Optional variables to pass to the task (`VAR=value`).
    verbose : bool
        If True, adds `--verbose` flag.
    taskfile : str | None
        Explicit Taskfile name (e.g. `"compile.Taskfile.yml"`).
        When None, ``task`` uses its default lookup (``Taskfile.yml``).
    """
    cmd: list[str] = [str(_resolve_task_binary()), task_name]
    if taskfile:
        cmd.extend(["--taskfile", taskfile])
    if verbose:
        cmd.append("--verbose")
    if task_vars:
        cmd.extend(f"{key}={value}" for key, value in task_vars.items())

    logger.info(f"Running: {' '.join(cmd)} (in {task_dir})")
    # The Taskfiles run `bit_gen`, which sits beside the interpreter and is not
    # on PATH after a `uv tool install` without `--with-executables-from`.
    # Appending keeps the user's own tools, such as `python3`, ahead of the
    # environment's.
    script_dir = Path(sys.executable).parent
    env = os.environ.copy()
    env["PATH"] = os.pathsep.join([env.get("PATH", ""), str(script_dir)])
    subprocess.run(cmd, cwd=task_dir, check=True, env=env)


_TEXT_CLONE_EXTENSIONS = {
    ".csv",
    ".list",
    ".v",
    ".vhd",
    ".vhdl",
    ".yaml",
    ".yml",
    ".tcl",
    ".sv",
}


def clone_tile_directory(
    src_dir: Path, dst_dir: Path, src_name: str, dst_name: str
) -> None:
    """Copy a tile directory and rename all occurrences of src_name to dst_name.

    Notes
    -----
    Only works correctly for tiles that follow the default FABulous tile naming
    scheme, where the tile name is used as a prefix for all files and internal
    references (e.g. `LUT4AB.csv`, `LUT4AB_switch_matrix.list`).

    Parameters
    ----------
    src_dir : Path
        Source tile directory to copy.
    dst_dir : Path
        Destination path for the cloned directory.
    src_name : str
        Tile name to replace in file contents and file/directory names.
    dst_name : str
        Replacement tile name.
    """
    shutil.copytree(src_dir, dst_dir)

    for f in dst_dir.rglob("*"):
        if f.is_file() and f.suffix in _TEXT_CLONE_EXTENSIONS:
            text = f.read_text(encoding="utf-8")
            if src_name in text:
                f.write_text(
                    text.replace(src_name, dst_name),
                    encoding="utf-8",
                    newline="\n",
                )

    # Rename deepest items first so parent paths remain valid when children move
    for item in sorted(dst_dir.rglob("*"), key=lambda p: len(p.parts), reverse=True):
        if src_name in item.name:
            item.rename(item.parent / item.name.replace(src_name, dst_name))


def resolve_tile(arg: str, tile_dir: Path) -> Path:
    """Resolve a tile name-or-path argument to a Path.

    An argument that is absolute or contains a directory separator is treated as
    a filesystem path; otherwise it is treated as a bare tile name and looked up
    under *tile_dir*.

    Parameters
    ----------
    arg : str
        Tile name or path supplied by the user.
    tile_dir : Path
        Project ``Tile/`` directory used for name-based lookup.

    Returns
    -------
    Path
        Resolved path (caller must validate existence as appropriate).
    """
    p = Path(arg)
    if p.is_absolute() or p.parent != Path():
        return p
    return tile_dir / arg


def confirm_overwrite(repl: "FABulousREPL", items: list[str], overwrite: bool) -> bool:
    """Ask whether to replace `items`, or fail when nobody can answer.

    Parameters
    ----------
    repl : FABulousREPL
        The REPL to ask through; a non-interactive one cannot answer.
    items : list[str]
        What would be replaced, as paths or descriptions.
    overwrite : bool
        Replace without asking.

    Returns
    -------
    bool
        True if the command may go ahead.

    Raises
    ------
    CommandError
        If `items` exist, `overwrite` is not given and the shell is not
        interactive.
    """
    if not items or overwrite:
        return True
    listing = "\n".join(f"  {item}" for item in items)
    if not repl.interactive:
        raise CommandError(
            f"This would replace:\n{listing}\nRerun with --overwrite to do so."
        )
    answer = repl.read_input(f"This replaces:\n{listing}\nContinue? [y/N] ")
    if answer.strip().lower() in ("y", "yes"):
        return True
    logger.info("Nothing was changed.")
    return False


def unregister_tile_in_fabric_csv(csv_path: Path, tile_dir: Path) -> bool:
    """Drop the entries of the tile or supertile in `tile_dir` from `csv_path`.

    Removes the `Tile` or `Supertile` entry for `<tile_dir>/<name>.csv` and
    every `Tile` entry inside a `<name>_sub<N>` folder, so a regenerated tile
    can be registered again, as a tile or a supertile, without its earlier
    subtiles. Other entries stay.

    Parameters
    ----------
    csv_path : Path
        Path to the fabric CSV file to update.
    tile_dir : Path
        Directory of the tile.

    Returns
    -------
    bool
        True if a `Tile` or `Supertile` entry for `<tile_dir>/<name>.csv` was
        removed, i.e. the tile was registered.
    """
    tile_dir = tile_dir.resolve()
    project_dir = csv_path.parent.resolve()
    tile_csv = tile_dir / f"{tile_dir.name}.csv"

    def entry_path(line: str) -> Path | None:
        kind, _, rest = line.partition(",")
        if kind not in ("Tile", "Supertile"):
            return None
        return (project_dir / rest.split(",")[0]).resolve()

    def is_stale(line: str) -> bool:
        path = entry_path(line)
        if path is None:
            return False
        return path == tile_csv or (
            path.parent.parent == tile_dir
            and bool(
                re.fullmatch(rf"{re.escape(tile_dir.name)}_sub\d+", path.parent.name)
            )
        )

    lines = csv_path.read_text(encoding="utf-8").splitlines(keepends=True)
    kept = [ln for ln in lines if not is_stale(ln.strip())]
    csv_path.write_text("".join(kept), encoding="utf-8", newline="\n")
    return any(entry_path(ln.strip()) == tile_csv for ln in lines)


def register_tile_in_fabric_csv(csv_path: Path, dst_dir: Path) -> None:
    """Append Tile/Supertile entries for `dst_dir` to `csv_path` before ParametersEnd.

    The CSV paths are written relative to the directory containing `csv_path`
    (i.e. the project root), so `dst_dir` may be anywhere on the filesystem.
    Detects whether `dst_dir` is a supertile by checking for subtile folders,
    i.e. sub-directories `<sub>` that hold a `<sub>/<sub>.csv`.

    Parameters
    ----------
    csv_path : Path
        Path to the fabric CSV file to update.
    dst_dir : Path
        Directory of the cloned tile.

    Raises
    ------
    ValueError
        If `csv_path` has no `ParametersEnd` line to insert the entries before.
    """
    dst_dir = dst_dir.resolve()
    dst_name = dst_dir.name
    project_dir = csv_path.parent.resolve()
    tile_rel = dst_dir.relative_to(project_dir, walk_up=True).as_posix()

    sub_tile_names = sorted(
        f.name for f in dst_dir.iterdir() if (f / f"{f.name}.csv").is_file()
    )
    lines = csv_path.read_text(encoding="utf-8").splitlines(keepends=True)
    ref_line = next((ln for ln in lines if ln.startswith("Tile,")), "")
    trailing = "," * (ref_line.rstrip("\n\r").count(",") - 1) if ref_line else ""

    new_entries: list[str] = []
    if sub_tile_names:
        for sub in sub_tile_names:
            new_entries.append(
                f"Tile,./{Path(tile_rel, sub, f'{sub}.csv')!s}{trailing}\n"
            )
        new_entries.append(
            f"Supertile,./{Path(tile_rel, f'{dst_name}.csv')!s}{trailing}\n"
        )
    else:
        new_entries.append(f"Tile,./{Path(tile_rel, f'{dst_name}.csv')!s}{trailing}\n")

    if not any(line.strip().startswith("ParametersEnd") for line in lines):
        raise ValueError(
            f"{csv_path} has no ParametersEnd line to register {dst_name} before; "
            "add the entries by hand."
        )
    result: list[str] = []
    for line in lines:
        if line.strip().startswith("ParametersEnd"):
            result.extend(new_entries)
        result.append(line)
    csv_path.write_text("".join(result), encoding="utf-8", newline="\n")


def write_pnr_model(artifacts: dict[str, str | bytes], out_dir: Path) -> None:
    """Write a place-and-route model's files into `out_dir`.

    The backend owns the file names and the file contents, so this only
    decides where they land and logs each one. A name may contain directories,
    which are created under `out_dir`.

    Parameters
    ----------
    artifacts : dict[str, str | bytes]
        File names, relative to `out_dir`, mapped to their content.
    out_dir : Path
        Directory the files are written to. Created if it does not exist.

    Raises
    ------
    PluginError
        If an artifact name resolves outside `out_dir`.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    root = out_dir.resolve()
    paths: dict[str, Path] = {}
    for name in artifacts:
        path = (root / name).resolve()
        if Path(name).is_absolute() or not path.is_relative_to(root):
            raise PluginError(
                f"Place-and-route backend returned the artifact name '{name}', "
                f"which resolves outside the output directory '{out_dir}'. "
                "Artifact names must be relative paths within it."
            )
        paths[name] = path

    for name, content in artifacts.items():
        path = paths[name]
        path.parent.mkdir(parents=True, exist_ok=True)
        logger.info(f"output file: {path}")
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8", newline="\n")


def make_hex(binfile: Path, outfile: Path) -> None:
    """Convert a binary file into hex file.

    Parameters
    ----------
    binfile : Path
        Path to binary file.
    outfile : Path
        Path to ouput hex file.

    Raises
    ------
    ValueError
        If the binary file exceeds MAX_BITBYTES.
    """
    with Path(binfile).open("rb") as f:
        bindata = f.read()

    if len(bindata) > MAX_BITBYTES:
        raise ValueError(
            f"{binfile} holds {len(bindata)} bytes, more than the "
            f"{MAX_BITBYTES} bytes the hex file can hold."
        )

    with Path(outfile).open("w", encoding="utf-8", newline="\n") as f:
        for i in range(MAX_BITBYTES):
            if i < len(bindata):
                print(f"{bindata[i]:02x}", file=f)
            else:
                print("0", file=f)


def wrap_with_except_handling(fun_to_wrap: Callable) -> Callable:
    """Wrap function with 'fun_to_wrap' with exception handling.

    Parameters
    ----------
    fun_to_wrap : Callable
        The function to be wrapped with exception handling.

    Returns
    -------
    Callable
        The wrapped function with exception handling.
    """

    def inter(*args: Any, **varargs: Any) -> None:  # noqa: ANN401
        """Execute 'fun_to_wrap' with arguments and exception handling.

        Parameters
        ----------
        *args : Any
            Positional arguments to pass to 'fun_to_wrap'.
        **varargs : Any
            Keyword arguments to pass to 'fun_to_wrap'.

        Raises
        ------
        Exception
            Reraises any exception caught during the execution of 'fun_to_wrap'.
        """
        try:
            args = ("",) if not args else (" ".join(args),)
            fun_to_wrap(*args, **varargs)
        except Exception:  # noqa: BLE001 - Catching all exceptions is ok here
            import traceback

            traceback.print_exc()
            logger.error("TCL command failed. Please check the logs for details.")
            raise

    return inter


def install_oss_cad_suite(destination_folder: Path, update: bool = False) -> None:
    """Download and extract the latest OSS CAD Suite.

    Set the `FAB_OSS_CAD_SUITE` environment variable in the .env file.

    Parameters
    ----------
    destination_folder: Path
        The folder where the OSS CAD Suite will be installed.
    update : bool
        If True, it will update the existing installation if it exists.

    Raises
    ------
    ConnectionError
        If the download fails or the request to GitHub fails.
    FileExistsError
        If the folder already exists and update is not set to True.
    ValueError
        If the operating system or architecture is not supported.
        If no valid archive is found for the current OS and architecture.
        If the file format of the downloaded archive is unsupported.
    """
    if OSS_CAD_SUITE_VERSION is None:
        github_releases_url = (
            "https://api.github.com/repos/YosysHQ/oss-cad-suite-build/releases/latest"
        )
    else:
        github_releases_url = (
            "https://api.github.com/repos/YosysHQ/oss-cad-suite-build/releases/tags/"
            f"{OSS_CAD_SUITE_VERSION}"
        )
    response = requests.get(github_releases_url, timeout=REQUEST_TIMEOUT_S)
    system = platform.system().lower()
    machine = platform.machine().lower()
    url = None

    # check if oss-cad-suite folder already exists
    ocs_folder = destination_folder / "oss-cad-suite"
    if ocs_folder.is_dir():
        if update:
            logger.warning(f"Updating existing installation in {ocs_folder.absolute()}")
            # remove existing files:
            for root, dirs, files in ocs_folder.walk(top_down=False):
                for name in files:
                    (root / name).unlink()
                for name in dirs:
                    (root / name).rmdir()
            ocs_folder.rmdir()
        else:
            raise FileExistsError(
                f"The folder {ocs_folder} already exists. Please set the update flag, "
                f"remove it or choose a different folder."
            )
    else:
        if not destination_folder.is_dir():
            logger.info(f"Creating folder {destination_folder.absolute()}")
            Path.mkdir(destination_folder, exist_ok=True)
        else:
            logger.info(
                f"Installing OSS-CAD-Suite to folder {destination_folder.absolute()}"
            )

    # format system and machine to match the OSS-CAD-Suite release naming
    if system not in ["linux", "windows", "darwin"]:
        raise ValueError(
            f"Unsupported operating system {system}. "
            f"Please install OSS-CAD-Suite manually."
        )
    if machine in ["x86_64", "amd64"]:
        machine = "x64"
    elif machine in ["aarch64", "arm64"]:
        machine = "arm64"
    else:
        raise ValueError(
            f"Unsupported architecture {machine}. "
            f"Please install OSS-CAD-Suite manually."
        )

    if response.status_code == 200:
        latest_release = response.json()
    else:
        raise ConnectionError(
            f"Failed to fetch latest OSS-CAD-Suite release: {response.status_code}"
        )

    # find the right release for the current system
    for asset in latest_release.get("assets", []):
        if ("tar.gz" in asset["name"] or "tgz" in asset["name"]) and (
            machine in asset["name"].lower() and system in asset["name"].lower()
        ):
            url = asset["browser_download_url"]
            break  # we assume that the first match is the right one
    if url is None or url == "":  # Changed == None to is None
        raise ValueError("No valid archive found in the latest release.")

    # Download the file
    ocs_archive = destination_folder / url.split("/")[-1]
    logger.info(f"Downloading OSS-CAD-Suite {url}")
    response = requests.get(url, stream=True, timeout=REQUEST_TIMEOUT_S)

    if response.status_code == 200:
        with Path(ocs_archive).open("wb") as file:
            file.writelines(response.iter_content(chunk_size=8192))
    else:
        raise ConnectionError(f"Failed to download file: {response.status_code}")

    # Extract the archive
    logger.info(f"Extracting OSS-CAD-Suite to {destination_folder.absolute()}")
    if ocs_archive.suffix in [".tar.gz", ".tgz"]:
        with tarfile.open(ocs_archive, "r:gz") as tar:
            tar.extractall(path=destination_folder, filter="data")
    else:
        raise ValueError(
            f"Unsupported file format. Please extract {ocs_archive} manually."
        )

    logger.info(f"Remove archive {ocs_archive}")
    ocs_archive.unlink()

    # Use user config directory for global .env file
    add_var_to_global_env("FAB_OSS_CAD_SUITE", str(ocs_folder.absolute()))

    # export oss-cad-suite to PATH
    os.environ["PATH"] += os.pathsep + str(ocs_folder / "bin")

    logger.info("OSS CAD Suite setup completed successfully.")


def update_project_version(project_dir: Path) -> bool:
    """Update the project version in the .env file.

    This function reads the current project version from the .env file and updates it
    to match the currently installed FABulous package version, provided there are no
    major version mismatches. Before the version is bumped, the project is upgraded
    to carry its own Yosys library (see `upgrade_to_yosys_library`).

    Parameters
    ----------
    project_dir : Path
        The path to the project directory containing the .FABulous/.env file.

    Returns
    -------
    bool
        `True` if the version was successfully updated, `False` otherwise.

    Raises
    ------
    ProjectUpgradeError
        If the `.env` file has no `FAB_PROJ_VERSION`, or if the project cannot be
        upgraded. The project is left unchanged.

    Notes
    -----
    The function will refuse to update if there is a major version mismatch between
    the project version and the package version, as this could indicate incompatibility.
    Every FABulous release since 2.0.0b1 writes `FAB_PROJ_VERSION` when it creates a
    project, so a project without it predates FABulous 2 and is not upgraded.
    """
    env_file = project_dir / ".FABulous" / ".env"
    package_version = Version(version("FABulous-FPGA"))

    project_version = get_key(env_file, "FAB_PROJ_VERSION")
    if project_version is None:
        raise ProjectUpgradeError(
            f"{env_file} has no FAB_PROJ_VERSION, so the project was not created by "
            "FABulous 2 or later, and projects from FABulous 1 cannot be upgraded. "
            + PRE_2_PROJECT_MIGRATION
        )
    if Version(project_version).major != package_version.major:
        logger.error(
            "There is a major version mismatch, cannot update project version."
        )
        return False

    upgrade_to_yosys_library(project_dir)
    set_key(env_file, "FAB_PROJ_VERSION", str(package_version))
    return True


class CommandPipeline:
    """Helper class to manage command execution with error handling.

    Parameters
    ----------
    repl_instance : FABulousREPL
        The REPL instance to use for command execution.
    force : bool
        If True, continues executing commands even if one fails.
    """

    def __init__(self, repl_instance: "FABulousREPL", force: bool = False) -> None:
        self.repl = repl_instance
        self.steps = []
        self.force = force
        self.final_exit_code = 0

    def add_step(
        self, command: str, error_message: str = "Command failed"
    ) -> "CommandPipeline":
        """Add a command step to the pipeline.

        Parameters
        ----------
        command : str
            The command string to execute.
        error_message : str
            Custom error message to use if the command fails.
            Defaults to "Command failed".

        Returns
        -------
        CommandPipeline
            Returns `self` to allow method chaining.
        """
        self.steps.append((command, error_message))
        return self

    def execute(self) -> bool:
        """Execute all steps in the pipeline.

        Executes each command step in sequence. If any command fails (exit code != 0),
        raises a PipelineCommandError with the associated error message.

        Returns
        -------
        bool
            True if all commands executed successfully.

        Raises
        ------
        PipelineCommandError
            If any command in the pipeline fails during execution.
        """
        for command, error_message in self.steps:
            self.repl.onecmd_plus_hooks(command)
            if self.repl.exit_code != 0:
                self.final_exit_code = self.repl.exit_code
                logger.error(
                    f"Command '{command}' execution failed with exit code "
                    f"{self.repl.exit_code}"
                )

                if not self.force:
                    raise PipelineCommandError(error_message)

        return self.final_exit_code == 0

    def get_exit_code(self) -> int:
        """Get the final exit code from pipeline execution."""
        return self.final_exit_code


def clone_git_repo(repo_url: str, target_dir: Path, branch: str = "main") -> None:
    """Clone `repo_url` at `branch` into `target_dir`, or pull an existing clone.

    Parameters
    ----------
    repo_url : str
        GitHub repository URL (e.g., "https://github.com/user/repo.git")
    target_dir : Path
        Local directory to clone/download to
    branch : str
        Git branch to checkout (default: "main")

    Raises
    ------
    FileNotFoundError
        If git application not found in PATH
    FileExistsError
        If `target_dir` exists but is not a checkout of `repo_url`.
    RuntimeError
        If `git pull` or `git clone` fails.
    """
    git = shutil.which("git")
    if git is None:
        raise FileNotFoundError("Application git not found in PATH")

    logger.info(f"Cloning repo {repo_url} (branch: {branch}) into {target_dir}")

    if target_dir.exists():
        if not (target_dir / ".git").exists():
            raise FileExistsError(
                f"Target directory {target_dir} exists but is not a git repository. "
                "Remove it or choose a different directory."
            )
        # Callers may run code from the checkout (FABulator's Maven
        # build), so only update a checkout of the requested repository.
        origin = subprocess.run(
            [git, "remote", "get-url", "origin"],
            cwd=target_dir,
            capture_output=True,
            text=True,
            check=False,
        ).stdout.strip()

        # A user may have cloned over SSH, so compare owner/repo only.
        def repo_id(url: str) -> str:
            url = re.sub(r"^(https://|git@)github\.com[:/]", "", url)
            return url.removesuffix(".git").lower()

        if repo_id(origin) != repo_id(repo_url):
            raise FileExistsError(
                f"{target_dir} is a checkout of {origin or 'an unknown remote'}, "
                f"not {repo_url}. Remove it or choose a different directory."
            )
        logger.info("Updating existing repository...")
        result = subprocess.run(
            [git, "pull", "origin", branch],
            cwd=target_dir,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        if result.returncode != 0:
            raise RuntimeError(
                f"git pull in {target_dir} failed: {result.stderr}. "
                "Resolve the repository state or remove the directory to re-clone."
            )
        logger.info("✓ Repository updated successfully")
        return

    logger.info("Cloning repository...")
    target_dir.parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        [
            git,
            "clone",
            "--branch",
            branch,
            "--depth",
            "1",
            repo_url,
            str(target_dir),
        ],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"git clone of {repo_url} failed: {result.stderr}")
    logger.info("✓ Repository cloned successfully")


def install_fabulator(install_dir: Path, verbose: bool = False) -> Path:
    """Install and build FABulator and set FABULATOR_ROOT environment variable.

    Clones FABulator into the specified directory, builds it with Maven and sets
    the FAB_FABULATOR_ROOT environment variable in the global .env file.

    Parameters
    ----------
    install_dir : Path
        The directory where FABulator will be installed.
    verbose : bool
        If True, show Maven's output while building.

    Returns
    -------
    Path
        The absolute path of the FABulator installation.

    Raises
    ------
    RuntimeError
        If Maven is missing or the build fails. A failed clone raises from
        `clone_git_repo`.
    """
    fabulator_dir = (install_dir / "FABulator").absolute()
    repo_url = "https://github.com/FPGA-Research/FABulator.git"

    mvn = shutil.which("mvn")
    if mvn is None:
        raise RuntimeError(
            "Application mvn (Java Maven) not found in PATH, "
            "please install it to build FABulator."
        )

    if not install_dir.exists():
        logger.info(f"Creating installation directory {install_dir}")
        install_dir.mkdir(parents=True, exist_ok=True)

    logger.info(f"Installing FABulator in {fabulator_dir}")

    # TODO: Update branch to main, when new release available
    clone_git_repo(repo_url, fabulator_dir, "develop")

    logger.info("Building FABulator with Maven, this may take a while")
    # Maven reports build errors on stdout, so without -v the output is
    # kept for the error message instead of being dropped.
    result = subprocess.run(
        [mvn, "-f", str(fabulator_dir / "pom.xml"), "compile"],
        stdout=None if verbose else subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"Building FABulator failed:\n{result.stdout or 'see output above'}"
        )

    add_var_to_global_env("FAB_FABULATOR_ROOT", str(fabulator_dir))
    return fabulator_dir


def start_fabulator(settings: "GlobalSettings") -> None:
    """Start FABulator detached, with its output in a log file.

    Runs the checkout in `fabulator_root` through Maven or, when that is not set,
    the `FABulator` command that the Nix package provides.

    FABulator runs until its window closes, so FABulous does not wait for it;
    a failure after the start only shows up in the log.

    Parameters
    ----------
    settings : GlobalSettings
        Supplies `fabulator_root` and the user config directory for the log.

    Raises
    ------
    EnvironmentNotSetError
        If no FABulator installation is found, or Maven is missing to run it.
    CommandError
        If the process cannot be started.
    """
    fabulator_root = settings.fabulator_root
    bundled = shutil.which("FABulator") if fabulator_root is None else None
    mvn = shutil.which("mvn")
    if bundled is not None:
        startup_cmd = [bundled]
    elif mvn is None:
        raise EnvironmentNotSetError(
            "Application mvn (Java Maven) not found in PATH, "
            "please install it to use FABulator."
        )
    elif fabulator_root is None:
        raise EnvironmentNotSetError(
            "FABulator installation not found (FAB_FABULATOR_ROOT not set). "
            "Run `install_fabulator` (or `FABulous install fabulator`)."
        )
    elif not (fabulator_root / "pom.xml").is_file():
        raise EnvironmentNotSetError(
            f"FAB_FABULATOR_ROOT is set to {fabulator_root} but it contains no "
            "FABulator pom.xml. Run `install_fabulator` (or "
            "`FABulous install fabulator`)."
        )
    else:
        startup_cmd = [mvn, "-f", str(fabulator_root / "pom.xml"), "javafx:run"]

    logger.info(f"Found FABulator installation at {bundled or fabulator_root}")
    settings.user_config_dir.mkdir(parents=True, exist_ok=True)
    log_file = settings.user_config_dir / "fabulator.log"
    try:
        # The child keeps its own handle, so closing ours here is fine. A new
        # session keeps Ctrl-C and a closing terminal from killing the GUI.
        with log_file.open("w", encoding="utf-8", newline="\n") as log:
            subprocess.Popen(
                startup_cmd,
                stdout=log,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                start_new_session=True,
                # An AppImage unmounts itself once no process holds the file
                # descriptors it handed us, so the GUI must inherit them.
                close_fds=False,
            )
    except (OSError, subprocess.SubprocessError) as e:
        raise CommandError(
            "Failed to start FABulator. Please ensure that FABulator is "
            "installed and that FAB_FABULATOR_ROOT, if set, is correct."
        ) from e
    logger.info(
        "Starting FABulator in the background. If it does not open, "
        f"check the log at {log_file}"
    )


def get_file_path(
    project_dir: Path,
    file_extension: str,
    *,
    last_run: bool = False,
    fabric: bool = False,
    tile: str | None = None,
    show_count: int = 0,
) -> str:
    """Get the file path for the specified file extension.

    Parameters
    ----------
    project_dir : Path
        Project root the search is anchored at.
    file_extension : str
        Extension to look for, without the leading dot.
    last_run : bool
        Take the most recently modified match instead of prompting.
        Defaults to False.
    fabric : bool
        Restrict the search to the `Fabric/` directory. Defaults to False.
    tile : str | None
        Restrict the search to a single tile directory. Defaults to None.
    show_count : int
        Number of candidates to offer when prompting. Defaults to 0.

    Returns
    -------
    str
        Path to the selected file.

    Raises
    ------
    FileNotFoundError
        If no matching file is found.
    """

    def get_latest(directory: Path, file_extension: str) -> str:
        """Get the latest modified file in a directory."""
        files = list(directory.glob(f"**/*.{file_extension}"))
        if not files:
            raise FileNotFoundError(
                f"No .{file_extension} files found in the specified directory."
            )
        latest_file = max(files, key=lambda f: f.stat().st_mtime)
        return str(latest_file)

    def get_option(f: Path, file_extension: str) -> str:
        title = "Select which file to view"
        files_list = sorted(
            f.glob(f"**/*.{file_extension}"),
            key=lambda f: f.stat().st_mtime,
            reverse=True,
        )[:show_count]
        if not files_list:
            raise FileNotFoundError(f"No .{file_extension} files found in '{f}'.")
        _, idx = pick(
            list(map(lambda x: str(x.relative_to(project_dir)), files_list)),
            title,
        )
        return str(files_list[cast("int", idx)])

    file: str = ""
    if last_run:
        if fabric:
            file = get_latest(project_dir / "Fabric", file_extension)
        elif tile is not None:
            file = get_latest(project_dir / "Tile" / tile, file_extension)
        else:
            file = get_latest(project_dir, file_extension)
    else:
        if fabric:
            file = get_option(project_dir / "Fabric", file_extension)
        elif tile is not None:
            file = get_option(project_dir / "Tile" / tile, file_extension)
        else:
            file = get_option(project_dir, file_extension)

    if not file:
        raise FileNotFoundError(
            f"No .{file_extension} files found in the specified directory."
        )
    return file
