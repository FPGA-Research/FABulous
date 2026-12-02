# Copyright 2021 University of Manchester
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# SPDX-License-Identifier: Apache-2.0
"""FABulous interactive shell.

This module provides the `FABulousREPL` shell for the FABulous FPGA framework,
supporting interactive and batch use for fabric generation, bitstream creation,
simulation, and project management.

The commands themselves live in the `cmd_*` modules as `cmd2.CommandSet` groups
and are registered in `FABulousREPL.__init__`. Only shell-level behaviour --
exception handling, exit, and script execution -- stays on this class.
"""

import os
import sys
import traceback
from pathlib import Path
from typing import Annotated
from weakref import WeakMethod

try:
    import tkinter as tk
except ModuleNotFoundError as e:
    raise ModuleNotFoundError(
        f"FABulous needs a Python with tkinter, and {sys.executable} has none. "
        "Install your distribution's tkinter package (e.g. `python3-tk`), or "
        "reinstall FABulous on a Python that includes it."
    ) from e

from cmd2 import (
    Cmd,
    Settable,
    Statement,
    categorize,
    with_annotated,
    with_category,
)
from cmd2.annotated import Argument
from loguru import logger

from fabulous.custom_exception import CommandError, PluginError
from fabulous.fabric_definition.define import HDLType
from fabulous.fabulous_api import FABulous_API
from fabulous.fabulous_repl.cmd_fabric_gen import FabricGenCommandSet
from fabulous.fabulous_repl.cmd_gui import GuiCommandSet
from fabulous.fabulous_repl.cmd_helper import HelperCommandSet
from fabulous.fabulous_repl.cmd_macro import MacroFlowCommandSet
from fabulous.fabulous_repl.cmd_script import ScriptCommandSet
from fabulous.fabulous_repl.cmd_setup import SetupCommandSet
from fabulous.fabulous_repl.cmd_timing import TimingCommandSet
from fabulous.fabulous_repl.cmd_user_design import UserDesignCommandSet
from fabulous.fabulous_repl.command_set_base import (
    CMD_FABRIC_FLOW,
    CMD_HELPER,
    CMD_OTHER,
    CMD_SCRIPT,
    CMD_USER_DESIGN_FLOW,
    META_DATA_DIR,
)
from fabulous.fabulous_repl.helper import (
    wrap_with_except_handling,
)
from fabulous.fabulous_settings import get_context
from fabulous.plugins.management import PluginCommands
from fabulous.plugins.manager import PluginManager

INTO_STRING = rf"""
     ______      ____        __
    |  ____/\   |  _ \      | |
    | |__ /  \  | |_) |_   _| | ___  _   _ ___
    |  __/ /\ \ |  _ <| | | | |/ _ \| | | / __|
    | | / ____ \| |_) | |_| | | (_) | |_| \__ \
    |_|/_/    \_\____/ \__,_|_|\___/ \__,_|___/


Welcome to FABulous shell
You have started the FABulous shell with following options:
{" ".join(sys.argv[1:])}

Type help or ? to list commands
To see documentation for a command type:
    help <command>
or
    ?<command>

To execute a shell command type:
    shell <command>
or
    !<command>

The shell support tab completion for commands and files

To run the complete FABulous flow with the default project, run the following command:
    run_fab
    compile_design ./user_design/sequential_16bit_en.v
    run_simulation fst ./user_design/sequential_16bit_en.bin
"""


class FABulousREPL(Cmd):
    """FABulous command-line interface for FPGA fabric generation and management.

    This class provides an interactive and non-interactive command-line interface
    for the FABulous FPGA framework. It supports fabric generation, bitstream creation,
    project management, and various utilities for FPGA development workflow.

    Parameters
    ----------
    writer_type : str
        The writer type to use for generating fabric.
    force : bool
        If True, force operations without confirmation, by default False
    interactive : bool
        If True, run in interactive REPL mode, by default False
    verbose : bool
        If True, enable verbose logging, by default False
    debug : bool
        If True, enable debug logging, by default False
    max_job : int
        Maximum number of parallel jobs, -1 to use all CPU cores, by default 4
    extra_plugins : list[str] | None
        Session plugin names, the `-m/--plugin` values, to load in addition
        to discovery, by default None
    skip_broken_plugins : bool | None
        If True, skip plugins that fail to load instead of raising. Defaults
        to None, which uses the project's `skip_broken_plugins` setting.

    Attributes
    ----------
    intro : str
        Introduction message displayed when REPL starts
    prompt : str
        Command prompt string displayed to users
    fabulous_api : FABulous_API
        Instance of the FABulous API for fabric operations
    project_dir : Path
        Current project directory path
    all_tile : list[str]
        List of all tile names in the current fabric
    csv_file : Path
        Path to the fabric CSV definition file
    plugin_manager : PluginManager
        Manager owning plugin discovery, registries and lifecycle hooks
    extension : str
        File extension for HDL files without the dot, "v" or "vhdl"
    fabric_loaded : bool
        True once `load_fabric` has built the in-memory fabric model
    force : bool
        If true, force operations without confirmation
    interactive : bool
        If true, run in interactive REPL mode
    max_job : int
        Maximum number of parallel jobs for tile generation

    Notes
    -----
    This shell extends `cmd2.Cmd` to provide command completion, a help system,
    and command history. It supports both interactive mode and batch script
    execution. The commands themselves are contributed by the `cmd_*` CommandSet
    modules.
    """

    intro: str = INTO_STRING
    prompt: str = "FABulous> "
    fabulous_api: FABulous_API
    project_dir: Path
    all_tile: list[str]
    csv_file: Path
    plugin_manager: PluginManager
    extension: str = "v"
    fabric_loaded: bool = False
    force: bool = False
    interactive: bool = True
    max_job: int = 4

    def __init__(
        self,
        writer_type: str,
        force: bool = False,
        interactive: bool = False,
        verbose: bool = False,
        debug: bool = False,
        max_job: int = 4,
        extra_plugins: list[str] | None = None,
        skip_broken_plugins: bool | None = None,
    ) -> None:
        self.plugin_manager = PluginManager.create(
            extra_plugins=extra_plugins or (), skip_broken=skip_broken_plugins
        )
        self.plugin_manager.notify_startup()

        super().__init__(
            persistent_history_file=f"{get_context().proj_dir}/{META_DATA_DIR}/.fabulous_history",
            allow_cli_args=False,
            command_sets=[
                HelperCommandSet(),
                ScriptCommandSet(),
                SetupCommandSet(),
                FabricGenCommandSet(),
                MacroFlowCommandSet(),
                GuiCommandSet(),
                TimingCommandSet(),
                UserDesignCommandSet(),
            ],
        )
        self.self_in_py = True
        self.aliases["quit"] = "exit"
        self.aliases["q"] = "exit"
        self.aliases["start_fabulator"] = "start_fabulator"
        self.aliases["fabulator"] = "start_fabulator"
        logger.info(f"Running at: {get_context().proj_dir}")

        if max_job == -1:
            if c := os.cpu_count():
                self.max_job = c
            else:
                logger.warning("Unable to determine CPU count, defaulting to 4")
                self.max_job = 4
        else:
            self.max_job = max_job

        try:
            hdl_type = HDLType(writer_type)
            writer = self.plugin_manager.make_writer(hdl_type)
        except (ValueError, PluginError) as exc:
            logger.critical(f"Cannot build a code generator for {writer_type!r}: {exc}")
            sys.exit(1)
        self.fabulous_api = FABulous_API(writer, plugin_manager=self.plugin_manager)

        self.project_dir = get_context().proj_dir
        self.add_settable(
            Settable("project_dir", Path, "The directory of the project", self)
        )

        self.csv_file = Path(self.project_dir / "fabric.csv").resolve()
        self.add_settable(
            Settable(
                "csv_file", Path, "The fabric file ", self, completer=Cmd.path_complete
            )
        )

        self.verbose = verbose
        self.add_settable(Settable("verbose", bool, "verbose output", self))

        self.force = force
        self.add_settable(Settable("force", bool, "force execution", self))

        self.interactive = interactive
        self.debug = debug
        if e := get_context().editor:
            logger.info("Setting to use editor from .FABulous/.env file")
            self.editor = e

        self.extension = self.fabulous_api.writer.file_extension.removeprefix(".")

        # cmd2's own builtins cannot be decorated at definition time, so they are
        # categorized here. FABulous commands live in CommandSets and take their
        # category from the set's DEFAULT_CATEGORY.
        categorize(
            [
                self.do_alias,
                self.do_edit,
                self.do_shell,
                self.do_set,
                self.do_history,
                self.do_shortcuts,
                self.do_help,
                self.do_macro,
            ],
            CMD_OTHER,
        )
        categorize(self.do_run_pyscript, CMD_SCRIPT)

        self.register_command_set(PluginCommands())
        for command_set in self.plugin_manager.collect_command_sets():
            self.register_command_set(command_set)

        self.tcl = tk.Tcl()
        # get_all_commands() includes commands provided by CommandSets, which are
        # bound to the instance (not the class), so iterating the class would miss them.
        for command in self.get_all_commands():
            func = getattr(self, f"do_{command}")
            self.tcl.createcommand(command, wrap_with_except_handling(WeakMethod(func)))

        self.disable_category(
            CMD_FABRIC_FLOW, "Fabric Flow commands are disabled until fabric is loaded"
        )
        self.disable_category(
            CMD_USER_DESIGN_FLOW,
            "User Design Flow commands are disabled until fabric is loaded",
        )
        self.disable_category(
            CMD_HELPER, "Helper commands are disabled until fabric is loaded"
        )

    def onecmd(
        self, statement: Statement | str, *, add_to_history: bool = True
    ) -> bool:
        """Override the onecmd method to handle exceptions."""
        self.exit_code = 0
        try:
            return super().onecmd(statement, add_to_history=add_to_history)
        except Exception as e:  # noqa: BLE001 - Catching all exceptions is ok here
            logger.debug(traceback.format_exc())
            logger.opt(exception=e).error(str(e))
            self.exit_code = 1
            if self.interactive:
                return False
            return not self.force

    @with_category(CMD_OTHER)
    @with_annotated
    def do_exit(self) -> bool:
        """Exit the FABulous shell and log info message."""
        logger.info("Exiting FABulous shell")
        return True

    # Stays on the shell class rather than moving into ScriptCommandSet: it
    # overrides cmd2's built-in `run_script` (which cmd2 also calls internally)
    # and cmd2 forbids a CommandSet from replacing an existing command. The
    # annotated signature deliberately differs from cmd2's raw-string one.
    @with_category(CMD_SCRIPT)
    @with_annotated
    def do_run_script(  # ty: ignore[incompatible-attribute-override]
        self,
        file: Annotated[Path, Argument(help_text="Path to the target file")],
    ) -> None:
        """Execute script.

        Lines starting with `#` are skipped. A failing line aborts the script
        unless force mode is on.
        """
        if not file.exists():
            raise FileNotFoundError(
                f"Cannot find {file} file, please check the path and try again."
            )

        logger.info(f"Execute script {file}")

        with file.open() as f:
            for line in f:
                if line.startswith("#"):
                    continue
                self.onecmd_plus_hooks(line.strip())
                if self.exit_code != 0:
                    if not self.force:
                        raise CommandError(
                            f"Script execution failed at line: {line.strip()}"
                        )
                    logger.error(
                        f"Script execution failed at line: {line.strip()} "
                        "but continuing due to force mode"
                    )

        logger.info("Script executed")
