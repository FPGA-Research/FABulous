"""FABulous command-line interface entry point.

This module provides the main entry point for the FABulous FPGA framework command-line
interface. It handles argument parsing, project setup, and REPL initialization.
"""

import os
import platform
import shutil
import sys
from enum import StrEnum
from importlib.metadata import version
from importlib.resources import as_file, files
from pathlib import Path
from typing import Annotated

import typer
from loguru import logger
from packaging.version import Version
from pydantic import ValidationError
from typer.main import get_command

from fabulous.custom_exception import (
    CommandError,
    EnvironmentNotSet,
    PipelineCommandError,
    ProjectUpgradeError,
)
from fabulous.fabric_definition.define import HDLType
from fabulous.fabulous_repl import FABulousREPL
from fabulous.fabulous_repl.helper import (
    PRE_2_PROJECT_MIGRATION,
    CommandPipeline,
    create_project,
    install_fabulator,
    install_oss_cad_suite,
    setup_logger,
    start_fabulator,
    update_project_version,
)
from fabulous.fabulous_repl.project_upgrade import BOTTOM_LEFT_ORIGIN_VERSION
from fabulous.fabulous_settings import (
    FAB_USER_CONFIG_DIR,
    _log_settings_validation_error,
    add_var_to_global_env,
    get_context,
    init_context,
)
from fabulous.plugins.manager import PluginManager

APP_NAME = "FABulous"

app = typer.Typer(
    rich_markup_mode="rich",
    help=(
        "[bold blue]FABulous FPGA Fabric Generator[/bold blue]\n\n"
        "A command line interface for FABulous FPGA fabric generation and management."
    ),
    no_args_is_help=True,
)

install_app = typer.Typer(
    help="Install external tools and dependencies.",
    no_args_is_help=True,
)
app.add_typer(install_app, name="install")


def version_callback(value: bool) -> None:
    """Print version information and exit."""
    if value:
        package_version = Version(version("FABulous-FPGA"))
        typer.echo(f"FABulous CLI {package_version.base_version}")
        raise typer.Exit


def validate_project_directory(value: str) -> Path:
    """Validate the project directory."""
    if not (Path(value) / ".FABulous").exists():
        raise ValueError(f"{value} is not a valid FABulous project")
    return Path(value)


ProjectDirType = Annotated[
    Path | None,
    typer.Option(
        "--project-dir",
        "-p",
        help="Directory path to project folder",
        parser=validate_project_directory,
        resolve_path=True,
        exists=True,
    ),
]

WriterType = Annotated[
    HDLType,
    typer.Option(
        "--writer",
        "-w",
        help="Set type of HDL code generated. System Verilog is not supported yet.",
        case_sensitive=False,
    ),
]

ForceType = Annotated[bool, typer.Option("--force", help="Enable force mode")]

PluginOptType = Annotated[
    list[str] | None,
    typer.Option(
        "--plugin",
        "-m",
        help="Load a session plugin (dotted module or directory). Repeatable.",
    ),
]

SkipBrokenType = Annotated[
    bool | None,
    typer.Option(
        "--skip-broken-plugins/--no-skip-broken-plugins",
        help="Warn and continue when an optional plugin fails to load. "
        "Defaults to the project's 'skip_broken_plugins' setting.",
    ),
]

plugins_app = typer.Typer(help="Manage FABulous plugins.", no_args_is_help=True)
app.add_typer(plugins_app, name="plugins")


@plugins_app.callback()
def plugins_callback(
    ctx: typer.Context,
    skip_broken_plugins: SkipBrokenType = None,
) -> None:
    """Carry the discovery policy to whichever `plugins` subcommand runs.

    Only `list` and `info` need a discovered manager, so they run discovery
    themselves. This lets `plugins uninstall` remove a plugin that fails to
    import.
    """
    ctx.obj = skip_broken_plugins


@plugins_app.command("list")
def plugins_list_cmd(ctx: typer.Context) -> None:
    """List discovered plugins."""
    typer.echo(PluginManager.create(skip_broken=ctx.obj).get_installed_plugins_str())


@plugins_app.command("info")
def plugins_info_cmd(ctx: typer.Context, name: str) -> None:
    """Show detail for a single plugin."""
    typer.echo(PluginManager.create(skip_broken=ctx.obj).get_plugin_info_str(name))


@plugins_app.command("install")
def plugins_install_cmd(spec: str) -> None:
    """Install a plugin package via uv."""
    _, message = PluginManager.install(spec)
    typer.echo(message)


@plugins_app.command("uninstall")
def plugins_uninstall_cmd(name: str) -> None:
    """Uninstall a plugin package via uv."""
    _, message = PluginManager.uninstall(name)
    typer.echo(message)


class NixShell(StrEnum):
    """Shell types supported by the nix development environment."""

    BASH = "bash"
    FISH = "fish"
    ZSH = "zsh"
    TCSH = "tcsh"
    CSH = "csh"


def load_default_fabric(repl: FABulousREPL) -> None:
    """Load the project's `fabric.csv` before `run` or `script` executes commands.

    A project may name its definition differently and load it with an explicit
    `load_fabric`, so a missing `fabric.csv` is skipped. A `fabric.csv` that
    exists but fails to load stops the run.

    Parameters
    ----------
    repl : FABulousREPL
        The REPL that runs the commands.

    Raises
    ------
    typer.Exit
        If `fabric.csv` exists but fails to load.
    """
    if not repl.csv_file.exists():
        logger.info(
            f"{repl.csv_file} not found, skipping the automatic fabric load. "
            "Load the fabric definition with `load_fabric <file>`."
        )
        return
    repl.onecmd_plus_hooks("load_fabric")
    if repl.exit_code:
        logger.error("Loading the fabric failed. Fix the fabric definition first.")
        raise typer.Exit(repl.exit_code)


class ScriptType(StrEnum):
    """Script execution modes supported by the ``script`` command."""

    FABULOUS = "fabulous"
    TCL = "tcl"


GLOBAL_FLAGS = {
    "--verbose",
    "-v",
    "--debug",
    "--log",
    "--global-dot-env",
    "-gde",
    "--project-dot-env",
    "-pde",
}


def reorder_options(argv: list[str]) -> list[str]:
    """Reorder global flags to be before subcommands.

    Rules:
    - Only flags whose (base) token (before any '=') is in GLOBAL_FLAGS are moved.
    - Supports both --opt=value and --opt value forms (second handled heuristically:
      if the next token does not start with '-' it is treated as that flag's value).
    - Flags already before the subcommand are left untouched.
    - Order among moved flags is preserved relative to their appearance after
      the subcommand.
    - If no registered subcommand is present, argv is returned unchanged.
    """
    if (
        len(argv) == 2
        and Path(argv[1]).exists()
        and (Path(argv[1]) / ".FABulous").exists()
    ):
        return ["FABulous", "--project-dir", argv[1], "start"]

    if len(argv) < 3:
        return argv

    command_names = {c.name for c in app.registered_commands}
    command_names |= {g.name for g in app.registered_groups}

    # Find first subcommand occurrence
    cmd_index = None
    for i, tok in enumerate(argv[1:], start=1):
        if tok in command_names:
            cmd_index = i
            break
    if cmd_index is None:
        return argv  # No subcommand -> nothing to reorder

    before = argv[:cmd_index]  # program + any already-leading global flags
    command = argv[cmd_index]
    after = argv[cmd_index + 1 :]

    moved: list[str] = []
    remaining: list[str] = []
    i = 0

    while i < len(after):
        tok = after[i]
        base = tok.split("=", 1)[0] if tok.startswith("--") else tok
        if base in GLOBAL_FLAGS:
            # Move the flag
            moved.append(tok)
            # If value is separated (no '=' and next token not an option),
            # treat as value
            if "=" not in tok and (i + 1) < len(after):
                nxt = after[i + 1]
                if not nxt.startswith("-"):
                    moved.append(nxt)
                    i += 1
        else:
            remaining.append(tok)
        i += 1

    if not moved:
        return argv

    return before + moved + [command] + remaining


@app.callback()
def common_options(
    ctx: typer.Context,
    project_dir: ProjectDirType = None,
    _version: Annotated[
        bool | None,
        typer.Option(
            "--version",
            help="Show version information",
            callback=version_callback,
            is_eager=True,
        ),
    ] = None,
    verbose: Annotated[
        int,
        typer.Option(
            "--verbose",
            "-v",
            count=True,
            help="Show detailed log information",
        ),
    ] = 0,
    debug: Annotated[
        bool | None,
        typer.Option(
            "--debug/--no-debug", help="Enable/disable debug mode", envvar="FAB_DEBUG"
        ),
    ] = None,
    log_file: Annotated[
        Path | None, typer.Option("--log", help="Log all output to file")
    ] = None,
    global_dot_env: Annotated[
        Path | None,
        typer.Option("--global-dot-env", "-gde", help="Set global .env file path"),
    ] = None,
    project_dot_env: Annotated[
        Path | None,
        typer.Option("--project-dot-env", "-pde", help="Set project .env file path"),
    ] = None,
) -> None:
    """Provide common options for all FABulous commands."""
    setup_logger(
        verbose,
        debug or False,
        log_file=log_file or Path(),
    )

    if "--help" in sys.argv:
        return

    subcommand = ctx.invoked_subcommand
    if subcommand in {"create-project", "c", "nix-env"}:
        return

    resolved_dir = project_dir or Path.cwd()
    in_project = (resolved_dir / ".FABulous").is_dir()
    # FABulator and the installers only need the global settings, so a project
    # that fails to load must not stop them.
    global_only = subcommand in {"start-fabulator", "fabulator", "install"} or (
        subcommand == "plugins" and not in_project
    )
    try:
        init_context(
            project_dir=resolved_dir,
            global_dot_env=global_dot_env,
            project_dot_env=project_dot_env,
            api_mode=global_only,
        )
    except ValidationError as e:
        _log_settings_validation_error(e, resolved_dir)
        raise typer.Exit(1) from None
    if verbose:
        get_context().verbose = verbose

    if platform.system() == "Windows":
        confirm_windows_use()

    # update-project-version is how an outdated project gets current.
    if not global_only and subcommand != "update-project-version":
        check_version_compatibility()


def confirm_windows_use() -> None:
    """Ask once whether to continue on native Windows, unless already acknowledged.

    Raises
    ------
    typer.Exit
        If the user chooses not to continue.
    """
    if get_context().windows_warning_acknowledged:
        return
    if not typer.confirm("Do you want to continue anyway?", default=False):
        logger.info("Exiting. Please use WSL for the best experience.")
        raise typer.Exit(0)
    if typer.confirm(
        "Do you want to remember this choice? (Will be saved to global .env)",
        default=True,
    ):
        add_var_to_global_env("FAB_WINDOWS_WARNING_ACKNOWLEDGED", "true")
        logger.info(
            "Choice saved. You won't be prompted again, "
            "but the warning will still be shown."
        )


def check_version_compatibility() -> None:
    """Stop on a project this FABulous cannot run and warn on an outdated one.

    Raises
    ------
    typer.Exit
        If the project sets no `FAB_PROJ_VERSION`, comes from an older major
        version, is newer than the installed package, or predates the bottom-left
        origin while the package does not.
    """
    settings = get_context()
    project_version = settings.proj_version
    package_version = Version(version("FABulous-FPGA"))

    if project_version is None:
        logger.error(
            f"{settings.proj_dir} sets no FAB_PROJ_VERSION, so it was not created by "
            f"FABulous 2 or later, and FABulous {package_version} cannot run "
            f"projects from FABulous 1. {PRE_2_PROJECT_MIGRATION}"
        )
        raise typer.Exit(1)

    if project_version.major < package_version.major:
        logger.error(
            f"{settings.proj_dir} was created by FABulous {project_version}, and "
            f"FABulous {package_version} cannot run projects from an older major "
            f"version. {PRE_2_PROJECT_MIGRATION}"
        )
        raise typer.Exit(1)

    if package_version.release < project_version.release:
        logger.error(
            f"{settings.proj_dir} was created by FABulous {project_version}, which is "
            f"newer than the installed FABulous {package_version}. Install FABulous "
            f"{project_version} or newer."
        )
        raise typer.Exit(1)

    if (
        project_version.release
        < BOTTOM_LEFT_ORIGIN_VERSION.release
        <= package_version.release
    ):
        logger.error(
            f"{settings.proj_dir} was created by FABulous {project_version}, so its "
            "user designs still use the top-left tile coordinates. Run "
            f"`FABulous -p {settings.proj_dir} update-project-version` to migrate it "
            "to the bottom-left origin."
        )
        raise typer.Exit(1)

    if project_version.release < package_version.release:
        logger.warning(
            f"{settings.proj_dir} was created by FABulous {project_version}. Run "
            f"`FABulous -p {settings.proj_dir} update-project-version` to upgrade it "
            f"to FABulous {package_version}."
        )


@app.command("create-project")
@app.command("c", hidden=True)
def create_project_cmd(
    project_dir: Annotated[Path, typer.Argument(help="Directory to create a project")],
    writer: WriterType = HDLType.VERILOG,
    overwrite: bool = False,
) -> None:
    """Create a new FABulous project.

    Alias: c
    """
    if project_dir.exists() and not overwrite:
        delete_existing = typer.confirm(
            f"Project directory {project_dir} already exists. Overwrite?"
        )
        if not delete_existing:
            logger.info("Project creation cancelled.")
            raise typer.Exit(0)
    create_project(project_dir, writer)
    logger.info(f"FABulous project created successfully at {project_dir}")


@install_app.command("oss-cad-suite")
def install_oss_cad_suite_cmd(
    directory: Annotated[
        Path | None, typer.Argument(help="Directory to install oss-cad-suite in")
    ] = None,
) -> None:
    """Install the oss-cad-suite in the specified directory.

    This will create a new directory called oss-cad-suite and install the suite there.
    If the directory already exists, it will be replaced. This also automatically adds
    the FAB_OSS_CAD_SUITE env var in the global FABulous .env file.
    """
    if directory is None:
        directory = FAB_USER_CONFIG_DIR

    install_oss_cad_suite(directory)
    logger.info(f"oss-cad-suite installed successfully at {directory}")


@install_app.command("fabulator")
def install_fabulator_cmd(
    directory: Annotated[
        Path | None, typer.Argument(help="Directory to install FABulator in")
    ] = None,
) -> None:
    """Install and build FABulator in the specified directory.

    This will create a new directory FABulator, install the suite there and build
    it with Maven; `-v` shows the build output. An existing FABulator checkout is
    updated and rebuilt; a checkout of another repository is refused. This also
    automatically adds the FABULATOR_ROOT env var in the global FABulous .env file.
    """
    if directory is None:
        directory = get_context().user_config_dir

    install_fabulator(directory, verbose=get_context().verbose >= 1)

    logger.info(f"FABulator installed successfully at {directory}")


@app.command("start-fabulator")
@app.command("fabulator", hidden=True)
def start_fabulator_cmd() -> None:
    """Start FABulator in the background; works inside or outside a project.

    Alias: fabulator
    """
    try:
        start_fabulator(get_context())
    except (EnvironmentNotSet, CommandError) as e:
        logger.error(e)
        raise typer.Exit(1) from None


@install_app.command("nix")
def install_nix_cmd() -> None:
    """Install Nix."""
    import shutil
    import subprocess

    if which := shutil.which("nix"):
        logger.warning(
            f"Nix is already installed at {which}, skipping installation."
            "Please follow the docs to setup the nix cache!"
        )
        return

    try:
        subprocess.run(
            "curl -L https://nixos.org/nix/install | sh", shell=True, check=True
        )
        logger.info("Nix installed successfully")
        config_path = Path().home() / ".config" / "nix" / "nix.conf"
        if (not config_path.exists()) or (
            config_path.exists() and (config_path.stat().st_size == 0)
        ):
            config_path.parent.mkdir(parents=True, exist_ok=True)
            config_path.write_text(
                "extra-experimental-features = nix-command flakes\n"
                "extra-substituters = https://nix-cache.fossi-foundation.org\n"
                "extra-trusted-public-keys = nix-cache.fossi-foundation.org:"
                "3+K59iFwXqKsL7BNu6Guy0v+uTlwsxYQxjspXzqLYQs="
            )
            logger.info("Nix binary cache configured successfully")
        else:
            logger.warning(
                f"Nix config file {config_path} already exists and is not empty, "
                "skipping binary cache configuration"
            )
    except subprocess.CalledProcessError as e:
        logger.error(f"Failed to install Nix: {e}")
        raise typer.Exit(1) from None


@app.command("nix-env")
def nix_env_cmd(
    flake_dir: Annotated[
        Path | None,
        typer.Option(
            "--flake-dir",
            "-f",
            help="Directory containing flake.nix. Defaults to bundled nix files.",
        ),
    ] = None,
    shell: Annotated[
        NixShell | None,
        typer.Option(
            "--shell",
            "-s",
            help=(
                "Shell to use (bash, fish, zsh, tcsh, csh). "
                "Auto-detected from $SHELL if not specified."
            ),
            case_sensitive=False,
        ),
    ] = None,
    no_check: Annotated[
        bool,
        typer.Option(
            "--no-check",
            help="Skip EDA tool verification on entry.",
        ),
    ] = False,
) -> None:
    """Drop into the Nix development environment with EDA tool verification.

    Enters a Nix dev shell and verifies that yosys, nextpnr, and openroad are installed
    and sourced from the Nix store. Use --no-check to skip the verification step.
    """
    # Check nix is installed
    if not shutil.which("nix"):
        logger.error("Nix is not installed. Run `FABulous install nix` to install it.")
        raise typer.Exit(1)

    # Resolve flake directory
    if flake_dir is not None:
        resolved_flake_dir = flake_dir.resolve()
        repo_root = None
    else:
        with as_file(files("fabulous_nix").joinpath("flake.nix")) as flake_file:
            resolved_flake_dir = flake_file.resolve().parent
        repo_root = resolved_flake_dir.parent

    if not (resolved_flake_dir / "flake.nix").exists():
        logger.error(
            f"flake.nix not found in {resolved_flake_dir}. "
            "Use --flake-dir to specify the directory containing flake.nix."
        )
        raise typer.Exit(1)

    # Detect shell (precedence: CLI option > FAB_NIX_SHELL setting > $SHELL)
    if shell is None:
        configured_shell = get_context().nix_shell
        selected_shell = (
            configured_shell or Path(os.environ.get("SHELL", "/bin/bash")).name
        )
        if selected_shell not in NixShell:
            raise ValueError(
                f"Shell '{selected_shell}' is not supported by the nix environment. "
                f"Pass --shell {'|'.join(NixShell)} or set FAB_NIX_SHELL."
            )
        shell = NixShell(selected_shell)

    logger.info(f"Entering Nix environment with {shell.value} shell...")

    env = os.environ.copy()
    env["FAB_NIX_SHELL"] = shell.value
    env["FAB_NIX_NO_CHECK"] = str(int(no_check or get_context().nix_no_check))
    if repo_root is not None:
        env["REPO_ROOT"] = str(repo_root)

    os.execvpe(
        "nix",
        [
            "nix",
            "develop",
            f"path:{resolved_flake_dir}#nix-env",
        ],
        env,
    )


@app.command("update-project-version")
def update_project_version_cmd() -> None:
    """Update project version to match package version."""
    logger.info(f"Using {get_context().proj_dir} directory as project directory")
    try:
        updated = update_project_version(get_context().proj_dir)
    except ProjectUpgradeError as e:
        logger.error(f"Project upgrade failed, nothing was changed: {e}")
        raise typer.Exit(1) from None
    if not updated:
        logger.error(
            "Failed to update project version. Please check the logs for more details."
        )
        raise typer.Exit(1)
    logger.info("Project version updated successfully")


@app.command("script")
def script_cmd(
    script_file: Annotated[
        Path,
        typer.Argument(
            help="Script file to execute",
            resolve_path=True,
            exists=True,
            dir_okay=False,
        ),
    ],
    script_type: Annotated[
        ScriptType | None,
        typer.Option(
            "--type",
            "-t",
            help="Override script type detection",
            case_sensitive=False,
        ),
    ] = None,
    force: ForceType = False,
    plugin: PluginOptType = None,
    skip_broken_plugins: SkipBrokenType = None,
) -> None:
    """Execute a script file with auto-detection of script type.

    Detects whether the script is a FABulous (.fab, .fs) or TCL (.tcl) script from
    its file extension. --type overrides the detection and is required for any other
    extension.

    If no project directory is specified, uses the current directory.
    """
    script_file = script_file.absolute()
    if script_type is None:
        match script_file.suffix.lower():
            case ".fab" | ".fs":
                script_type = ScriptType.FABULOUS
            case ".tcl":
                script_type = ScriptType.TCL
            case _:
                logger.error(
                    f"Cannot detect the script type of {script_file} from its "
                    "extension. Use .fab, .fs or .tcl, or pass --type fabulous|tcl."
                )
                raise typer.Exit(1)

    repl = FABulousREPL(
        writer_type=get_context().proj_lang,
        force=force,
        debug=get_context().debug,
        extra_plugins=plugin,
        skip_broken_plugins=skip_broken_plugins,
    )
    # Change to project directory

    load_default_fabric(repl)

    # Check if script file exists before trying to execute
    if not script_file.exists():
        logger.error(f"Script file {script_file} does not exist")
        raise typer.Exit(1)

    match script_type:
        case ScriptType.FABULOUS:
            repl.onecmd_plus_hooks(f"run_script {script_file}")
            if repl.exit_code:
                logger.error(
                    f"FABulous script {script_file} execution failed with "
                    f"exit code {repl.exit_code}"
                )
                raise typer.Exit(repl.exit_code)
            logger.info(f"FABulous script {script_file} executed successfully")
        case ScriptType.TCL:
            repl.onecmd_plus_hooks(f"run_tcl {script_file}")
            if repl.exit_code:
                logger.error(
                    f"TCL script {script_file} execution failed with "
                    f"exit code {repl.exit_code}"
                )
                raise typer.Exit(repl.exit_code)
            logger.info(f"TCL script {script_file} executed successfully")


@app.command("start")
@app.command("s", hidden=True)
def start_cmd(
    force: ForceType = False,
    plugin: PluginOptType = None,
    skip_broken_plugins: SkipBrokenType = None,
) -> None:
    """Start FABulous in interactive mode. Alias: s.

    This is the main command for running FABulous in interactive mode or with scripts.
    If no project directory is specified, uses the current directory.
    """
    repl = FABulousREPL(
        get_context().proj_lang,
        force=force,
        interactive=True,
        verbose=get_context().verbose >= 2,
        debug=get_context().debug,
        extra_plugins=plugin,
        skip_broken_plugins=skip_broken_plugins,
    )
    repl.onecmd_plus_hooks("load_fabric")
    repl.cmdloop()


@app.command("run")
@app.command("r", hidden=True)
def run_cmd(
    commands: Annotated[
        list[str] | None,
        typer.Argument(
            help=(
                "Commands to execute (separated by semicolon + whitespace: "
                "'cmd1; cmd2')"
            ),
            parser=lambda cmds: [
                cmd.strip() for cmd in cmds.split("; ") if cmd.strip()
            ],
            callback=lambda cmds: cmds[0] if cmds else None,
        ),
    ] = None,
    force: ForceType = False,
    plugin: PluginOptType = None,
    skip_broken_plugins: SkipBrokenType = None,
) -> None:
    """Run commands directly in a FABulous project.

    Alias: r
    """
    repl = FABulousREPL(
        get_context().proj_lang,
        force=force,
        interactive=True,
        verbose=get_context().verbose >= 2,
        debug=get_context().debug,
        extra_plugins=plugin,
        skip_broken_plugins=skip_broken_plugins,
    )

    # Change to project directory
    logger.info(f"Setting current working directory to: {get_context().proj_dir}")
    load_default_fabric(repl)
    # Ensure commands is a list
    if isinstance(commands, str):
        commands = [commands]
    if commands is None or commands == [""] or commands == []:
        logger.warning("No commands provided, exiting")
        return

    # Create and execute command pipeline
    pipeline = CommandPipeline(repl, force=force)

    # Add all commands to pipeline
    for cmd in commands:
        pipeline.add_step(cmd, f"Command '{cmd}' execution failed")

    try:
        # Execute pipeline
        success = pipeline.execute()

        if success:
            logger.info(f'Commands "{"; ".join(commands)}" executed successfully')
        else:
            logger.error(
                f"Commands completed with errors (exit code {pipeline.get_exit_code()})"
            )

    except PipelineCommandError:
        # Handle any pipeline errors that weren't caught by force flag
        # Don't log additional error message as CommandPipeline already logged it
        raise typer.Exit(1) from None

    # Always report the final exit code, even with --force
    final_exit_code = pipeline.get_exit_code()
    if final_exit_code != 0:
        raise typer.Exit(final_exit_code)


def main() -> None:
    """Entry point for the application."""
    # Check for Windows and show warning (before any command processing)
    if platform.system() == "Windows":
        # Always show warning for Windows systems
        logger.warning(
            "FABulous is not officially supported on native Windows. "
            "You are using it at your own risk - errors may occur.\n"
            "For the best experience, please use Windows Subsystem for Linux (WSL).\n"
            "For more information, visit: https://docs.microsoft.com/en-us/windows/wsl/install"
        )

    try:
        if len(sys.argv) == 1:
            app()
        sys.argv = reorder_options(sys.argv)
        for i in sys.argv[1:]:
            if (
                i in [i.name for i in app.registered_commands]
                or i in [g.name for g in app.registered_groups if g.name]
                or i == "--help"
            ):
                app()
                break
        else:
            convert_legacy_args_with_deprecation_warning()
    except typer.Exit as e:
        sys.exit(e.exit_code)
    except Exception as e:  # noqa: BLE001 General overall capture
        logger.opt(exception=e).error(f"Unexpected error: {e}")
        sys.exit(1)


def convert_legacy_args_with_deprecation_warning() -> None:
    """Convert legacy argparse arguments to new Typer commands."""
    import argparse
    import sys
    from pathlib import Path

    parser = argparse.ArgumentParser(
        description="The command line interface for FABulous"
    )

    create_group = parser.add_mutually_exclusive_group()

    create_group.add_argument(
        "-c",
        "--createProject",
        default=False,
        action="store_true",
        help="Create a new project",
    )

    create_group.add_argument(
        "-iocs",
        "--install_oss_cad_suite",
        help=(
            "Install the oss-cad-suite in the directory."
            "This will create a new directory called oss-cad-suite in the provided "
            "directory and install the oss-cad-suite there."
            "If there is already a directory called oss-cad-suite, it will be removed "
            "and replaced with a new one."
            "This will also automatically add the FAB_OSS_CAD_SUITE env var in the "
            "global FABulous .env file. "
        ),
        action="store_true",
        default=False,
    )

    script_group = parser.add_mutually_exclusive_group()

    parser.add_argument(
        "project_dir",
        default="",
        nargs="?",
        help="The directory to the project folder",
    )

    script_group.add_argument(
        "-fs",
        "--FABulousScript",
        default=None,
        help=(
            "Run FABulous with a FABulous script. A FABulous script is a text file "
            "containing only FABulous commands. This will automatically exit the REPL "
            "once the command finish execution, and the exit will always happen "
            "gracefully."
        ),
        type=Path,
    )

    script_group.add_argument(
        "-ts",
        "--TCLScript",
        default=None,
        help=(
            "Run FABulous with a TCL script. A TCL script is a text file containing "
            "a mix of TCL commands and FABulous commands. This will automatically exit "
            "the REPL once the command finish execution, and the exit will always "
            "happen gracefully."
        ),
        type=Path,
    )

    script_group.add_argument(
        "-p",
        "--commands",
        type=str,
        help=(
            "execute <commands> (to chain commands, separate them with semicolon + "
            "whitespace: 'cmd1; cmd2')"
        ),
    )

    parser.add_argument(
        "-log",
        default="",
        type=Path,
        nargs="?",
        const="FABulous.log",
        help="Log all the output from the terminal",
    )

    parser.add_argument(
        "-w",
        "--writer",
        choices=["verilog", "vhdl"],
        type=lambda s: s.lower(),
        help=(
            "Set the type of HDL code generated by the tool. Currently support Verilog "
            "and VHDL (Default using Verilog)"
        ),
        default="verilog",
    )

    parser.add_argument(
        "-md",
        "--metaDataDir",
        default=".FABulous",
        nargs=1,
        help="Set the output directory for the meta data files eg. pip.txt, bel.txt",
    )

    parser.add_argument(
        "-v",
        "--verbose",
        default=False,
        action="count",
        help="Show detailed log information including function and line number.",
    )

    parser.add_argument(
        "-gde",
        "--globalDotEnv",
        help="Set the global .env file path. Default is ~/.config/FABulous/.env",
        type=Path,
    )

    parser.add_argument(
        "-pde",
        "--projectDotEnv",
        help="Set the project .env file path. Default is $FAB_PROJ_DIR/.env",
        type=Path,
    )

    parser.add_argument(
        "--force",
        action="store_true",
        help=(
            "Force the command to run and ignore any errors. This feature does not "
            "work for the TCLScript argument"
        ),
    )

    parser.add_argument("--debug", action="store_true", help="Enable debug mode")

    parser.add_argument(
        "--version",
        action="version",
        version=f"FABulous CLI {Version(version('FABulous-FPGA')).base_version}",
    )

    parser.add_argument(
        "--update-project-version",
        action="store_true",
        help="Update the project version to match the FABulous package version",
    )

    args = parser.parse_args()

    setup_logger(args.verbose, args.debug, log_file=args.log)

    # Show deprecation warning
    logger.warning(
        "You are using deprecated argparse-style arguments. "
        "Please migrate to the new typer-based commands:\n"
        r"  FABulous --createProject \<dir> → FABulous create-project \<dir>"
        "\n"
        r"  FABulous --install_oss_cad_suite → FABulous install oss-cad-suite \<dir>"
        "\n"
        r"  FABulous \<project_dir> --commands \<cmd> → FABulous -p \<project_dir> run "
        r"\<cmd>"
        "\n"
        r"  FABulous \<project_dir>  → FABulous -p \<project_dir> start"
        "\n"
        r"  FABulous \<project_dir> --debug  → FABulous --debug start \<project_dir>"
        "\n"
        "  See 'FABulous --help' for more information."
    )

    project_dir = Path(args.project_dir).resolve().absolute()

    if args.createProject:
        # Convert to: FABulous create-project <project_dir>
        if not args.project_dir:
            logger.error("Project directory is required when creating a project")
            raise typer.Exit(2) from None
        create_project_cmd(project_dir, HDLType[args.writer.upper()])
        sys.exit(0)

    if args.install_oss_cad_suite:
        # Convert to: FABulous install oss-cad-suite <directory> [options]
        install_oss_cad_suite_cmd(project_dir)
        sys.exit(0)

    legacy_ctx = typer.Context(get_command(app))
    if args.update_project_version:
        legacy_ctx.invoked_subcommand = "update-project-version"
    common_options(
        ctx=legacy_ctx,
        project_dir=project_dir if args.project_dir else None,
        verbose=args.verbose,
        debug=args.debug,
        log_file=args.log,
        global_dot_env=args.globalDotEnv,
        project_dot_env=args.projectDotEnv,
    )
    if args.update_project_version:
        update_project_version_cmd()
    elif args.FABulousScript:
        # Convert legacy --FABulousScript to new typer script command
        # Use the new Typer script command internally
        # Pass None when no project directory provided to trigger dotenv resolution
        try:
            script_cmd(
                script_file=args.FABulousScript,
                script_type=ScriptType.FABULOUS,
                force=args.force,
            )
        except typer.Exit as e:
            sys.exit(e.exit_code)
    elif args.TCLScript:
        # Convert legacy --TCLScript to new typer script command
        # Use the new Typer script command internally
        # Pass None when no project directory provided to trigger dotenv resolution
        try:
            script_cmd(
                script_file=args.TCLScript,
                script_type=ScriptType.TCL,
                force=args.force,
            )
        except typer.Exit as e:
            sys.exit(e.exit_code)
    elif args.commands is not None:
        # Convert legacy --commands to new typer run command
        # Parse commands first to handle empty case
        parsed_commands = [
            cmd.strip() for cmd in args.commands.split("; ") if cmd.strip()
        ]

        # Handle empty commands case - exit gracefully
        if not parsed_commands:
            logger.info("No commands provided, exiting")
            sys.exit(0)

        # Use the new Typer run command internally
        # Pass None when no project directory provided to trigger dotenv resolution
        try:
            run_cmd(
                commands=parsed_commands,
                force=args.force,
            )
        except typer.Exit as e:
            sys.exit(e.exit_code)
    else:
        # Convert legacy start to new typer start command
        # Use the new Typer start command internally
        # Pass None when no project directory provided to trigger dotenv resolution
        try:
            start_cmd(force=args.force)
        except typer.Exit as e:
            sys.exit(e.exit_code)

    sys.exit(0)


if __name__ == "__main__":
    main()
