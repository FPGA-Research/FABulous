"""Upgrade a project created by an older FABulous.

Yosys 0.67 stopped shipping the FABulous primitives and technology maps, which a
project now carries in `yosys/`. `upgrade_to_yosys_library` copies that library
into the project and rewrites the synthesis invocation of `Test/Taskfile.yml` and
`Test/Makefile` into the form the current templates ship.

`upgrade_to_bottom_left_origin` renames the `BEL` placement constraints of the
user designs from the top-left tile coordinates of older FABulous to the
bottom-left ones.

TODO(3.0): remove, together with the rest of the support for Yosys <= 0.66 and
for projects created before the `yosys/` library folder existed.
"""

import filecmp
import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import NamedTuple

from dotenv import dotenv_values
from loguru import logger
from packaging.version import Version

from fabulous.custom_exception import ProjectUpgradeError
from fabulous.fabric_cad.gen_npnr_model import gen_nextpnr_model
from fabulous.fabric_definition.define import HDLType
from fabulous.fabric_definition.fabric import Fabric
from fabulous.fabric_definition.yosys_obj import YosysModule
from fabulous.fabric_files import PACKAGED_YOSYS_LIB, TEMPLATE_DIR
from fabulous.fabric_generator.parser.parse_csv import parse_fabric_csv
from fabulous.fabulous_settings import get_context
from fabulous.tools.yosys import YosysTool

BOTTOM_LEFT_ORIGIN_VERSION = Version("2.4.0")

# The run-yosys variable every Taskfile since FABulous 2.0.0 declares; the
# library probe goes right after it.
_TASKFILE_ANCHORS = (
    "      CUSTOM_PRIMS:\n"
    '        sh: \'[ -f "{{.USER_DESIGN_DIR}}/custom_prims.v" ] && echo '
    '"-extra-plib {{.USER_DESIGN_DIR}}/custom_prims.v" || true\'\n',
)
_MAKEFILE_ANCHORS = (
    "ifneq ($(wildcard ${USER_DESIGN_DIR}/custom_prims.v),)\n"
    "\t\tCUSTOM_PRIMS=-extra-plib ${USER_DESIGN_DIR}/custom_prims.v\n"
    "endif\n",
)

# Every synthesis line the templates have shipped since FABulous 2.0.0b1.
_PRE_REWORK_SYNTH_CMDS: dict[HDLType, tuple[str, ...]] = {
    HDLType.VERILOG: (
        "          SYNTH_CMD: 'synth_fabulous -top {{.TOP_WRAPPER}} -json "
        "{{.RESOLVED_JSON_FILE}} {{.CUSTOM_PRIMS}} "
        '{{.SYNTH_EXTRA_ARGS | default ""}}\'',
        '          SYNTH_CMD: "synth_fabulous -top {{.TOP_WRAPPER}} -json '
        "{{.RESOLVED_JSON_FILE}} {{.CUSTOM_PRIMS}} "
        '{{.SYNTH_EXTRA_ARGS | default \\"\\"}}"',
        '          SYNTH_CMD: "synth_fabulous -top {{.TOP_WRAPPER}} -json '
        '{{.BUILD_DIR}}/{{.DESIGN}}.json {{.CUSTOM_PRIMS}}"',
    ),
    HDLType.VHDL: (
        '          SYNTH_CMD: "ghdl {{.RESOLVED_DESIGN_FILES}} -e {{.DESIGN}}; '
        "read_verilog {{.RESOLVED_TOP_WRAPPER_FILE}}; synth_fabulous -top "
        "{{.TOP_WRAPPER}} -json {{.RESOLVED_JSON_FILE}} {{.CUSTOM_PRIMS}} "
        '{{.SYNTH_EXTRA_ARGS | default \\"\\"}};"',
        '          SYNTH_CMD: "ghdl {{.USER_DESIGN_DIR}}/{{.DESIGN}}.vhdl -e '
        "{{.DESIGN}}; read_verilog {{.USER_DESIGN_DIR}}/{{.TOP_WRAPPER}}.v; "
        "synth_fabulous -top {{.TOP_WRAPPER}} -json {{.BUILD_DIR}}/{{.DESIGN}}.json "
        '{{.CUSTOM_PRIMS}};"',
    ),
}
# FABulous 2.0.0b1 to 2.0.0b4 call `yosys` by name and define no YOSYS variable.
_PRE_REWORK_YOSYS_RECIPES: dict[HDLType, tuple[str, ...]] = {
    HDLType.VERILOG: (
        '\t${YOSYS} -p "synth_fabulous -top ${TOP_WRAPPER} -json '
        '${BUILD_DIR}/${DESIGN}.json ${CUSTOM_PRIMS}" ${USER_DESIGN_VERILOG} '
        "${TOP_WRAPPER_VERILOG}",
        '\tyosys -p "synth_fabulous -top ${TOP_WRAPPER} -json '
        '${BUILD_DIR}/${DESIGN}.json ${CUSTOM_PRIMS}" ${USER_DESIGN_VERILOG} '
        "${TOP_WRAPPER_VERILOG}",
    ),
    HDLType.VHDL: (
        '\t${YOSYS} -m ghdl -p "ghdl ${USER_DESIGN_VHDL} -e ${DESIGN}; read_verilog '
        "${TOP_WRAPPER_VERILOG}; synth_fabulous -top ${TOP_WRAPPER} -json "
        '${BUILD_DIR}/${DESIGN}.json ${CUSTOM_PRIMS};"',
        '\tyosys -m ghdl -p "ghdl ${USER_DESIGN_VHDL} -e ${DESIGN}; read_verilog '
        "${TOP_WRAPPER_VERILOG}; synth_fabulous -top ${TOP_WRAPPER} -json "
        '${BUILD_DIR}/${DESIGN}.json ${CUSTOM_PRIMS};"',
    ),
}
# The probe runs ${YOSYS}, so the recipe must run the same binary.
_MAKEFILE_RENAMES = {"\tyosys ": "\t${YOSYS} "}
_MAKEFILE_YOSYS_DEF = "YOSYS?=$(or $(FAB_YOSYS_PATH),yosys)\n"


def _template_probe_block(template: Path, next_token: str) -> str:
    """Return the Yosys library probe of a template, from its TODO to its end.

    Parameters
    ----------
    template : Path
        Template Taskfile or Makefile.
    next_token : str
        First token of the line that follows the probe; an empty string
        matches a blank line.

    Returns
    -------
    str
        The probe lines, newline-terminated.

    Raises
    ------
    ProjectUpgradeError
        If the template carries no probe.
    """
    lines = template.read_text().splitlines(keepends=True)
    starts = [i for i, line in enumerate(lines) if "TODO(3.0): drop Yosys" in line]
    ends = [
        i
        for i, line in enumerate(lines)
        if line.strip().partition(" ")[0] == next_token
    ]
    if len(starts) != 1 or not any(end > starts[0] for end in ends):
        raise ProjectUpgradeError(f"No Yosys library probe found in {template}")
    end = min(end for end in ends if end > starts[0])
    return "".join(lines[starts[0] : end])


def _upgraded_synth_file(
    path: Path,
    *,
    known_lines: tuple[str, ...],
    anchors: tuple[str, ...],
    probe: str,
    custom_prims_ref: str,
    lib_args_ref: str,
    renames: dict[str, str],
) -> str | None:
    """Return `path` with the library probe added to its synthesis invocation.

    Parameters
    ----------
    path : Path
        Taskfile or Makefile to upgrade.
    known_lines : tuple[str, ...]
        The synthesis lines a pre-rework template of the project's language
        shipped.
    anchors : tuple[str, ...]
        The known forms of the text the probe is inserted after.
    probe : str
        The probe of the current template.
    custom_prims_ref : str
        Reference to the custom primitives in the synthesis line.
    lib_args_ref : str
        Reference to the library options, placed before `custom_prims_ref`.
    renames : dict[str, str]
        Replacements applied to the synthesis line on top of adding
        `lib_args_ref`.

    Returns
    -------
    str | None
        The upgraded text, or `None` if `path` is already upgraded.

    Raises
    ------
    ProjectUpgradeError
        If the synthesis line or the anchor is not in a known pre-rework form.
    """
    text = path.read_text()
    lines = text.splitlines()
    if any(lib_args_ref in line and custom_prims_ref in line for line in lines):
        return None

    matches = [i for i, line in enumerate(lines) if line in known_lines]
    if len(matches) != 1:
        expected = "\n".join(known_lines)
        raise ProjectUpgradeError(
            f"{path}: found {len(matches)} synthesis lines in a known pre-rework "
            f"form, expected exactly one of:\n{expected}"
        )
    present = [anchor for anchor in anchors if anchor in text]
    if len(present) != 1 or text.count(present[0]) != 1:
        expected = "\n".join(anchors)
        raise ProjectUpgradeError(
            f"{path}: expected exactly one occurrence of one of:\n{expected}"
        )
    new_line = lines[matches[0]].replace(
        custom_prims_ref, f"{lib_args_ref} {custom_prims_ref}"
    )
    for old, new in renames.items():
        new_line = new_line.replace(old, new)
    lines[matches[0]] = new_line
    upgraded = "\n".join(lines) + ("\n" if text.endswith("\n") else "")
    return upgraded.replace(present[0], present[0] + probe)


def upgrade_to_yosys_library(project_dir: Path) -> None:
    """Upgrade a project to carry and use its own Yosys library.

    Copies the files of the packaged `yosys/` library that the project lacks,
    then adds the library options to the synthesis invocation of
    `Test/Taskfile.yml` and `Test/Makefile`, keeping the original of each
    changed file as `<file>.bak`. A Makefile that calls `yosys` by name is
    switched to `${YOSYS}`, the binary the probe runs. Every check runs before
    the first write, so a failure leaves the project untouched. Files already
    in the current form are left alone, which makes the upgrade idempotent.

    The project language comes from the current context, which must be the
    project at `project_dir`.

    Parameters
    ----------
    project_dir : Path
        Root of the FABulous project.

    Raises
    ------
    ProjectUpgradeError
        If the project language is unsupported, neither `Test/Taskfile.yml` nor
        `Test/Makefile` exists, a synthesis invocation is in an unknown form, a
        `.bak` file to be written already exists, or a file in `yosys/` differs
        from the packaged library.
    """
    lang = get_context().proj_lang
    if lang not in _PRE_REWORK_SYNTH_CMDS:
        raise ProjectUpgradeError(
            f"No FABulous project template exists for {lang}, expected one of "
            f"{sorted(_PRE_REWORK_SYNTH_CMDS)}"
        )
    template_test_dir = TEMPLATE_DIR / f"FABulous_project_template_{lang}" / "Test"
    test_dir = project_dir / "Test"

    taskfile = test_dir / "Taskfile.yml"
    makefile = test_dir / "Makefile"
    if not taskfile.is_file() and not makefile.is_file():
        raise ProjectUpgradeError(f"Neither {taskfile} nor {makefile} found")

    upgrades: dict[Path, str] = {}
    # FABulous 2.0.0b1 to 2.0.0b4 ship no Taskfile.
    if not taskfile.is_file():
        logger.info(f"{taskfile} not found, nothing to upgrade")
    else:
        taskfile_text = _upgraded_synth_file(
            taskfile,
            known_lines=_PRE_REWORK_SYNTH_CMDS[lang],
            anchors=_TASKFILE_ANCHORS,
            probe=_template_probe_block(
                template_test_dir / "Taskfile.yml", "RESOLVED_DESIGN_FILES:"
            ),
            custom_prims_ref="{{.CUSTOM_PRIMS}}",
            lib_args_ref="{{.SYNTH_LIB_ARGS}}",
            renames={},
        )
        if taskfile_text is None:
            logger.info(f"{taskfile} already passes the Yosys library")
        else:
            upgrades[taskfile] = taskfile_text

    if not makefile.is_file():
        logger.info(f"{makefile} not found, nothing to upgrade")
    else:
        defines_yosys = any(
            line.partition("=")[0].rstrip("?").strip() == "YOSYS"
            for line in makefile.read_text().splitlines()
        )
        makefile_text = _upgraded_synth_file(
            makefile,
            known_lines=_PRE_REWORK_YOSYS_RECIPES[lang],
            anchors=_MAKEFILE_ANCHORS,
            probe="\n"
            + ("" if defines_yosys else _MAKEFILE_YOSYS_DEF)
            + _template_probe_block(template_test_dir / "Makefile", ""),
            custom_prims_ref="${CUSTOM_PRIMS}",
            lib_args_ref="${SYNTH_LIB_ARGS}",
            renames=_MAKEFILE_RENAMES,
        )
        if makefile_text is None:
            logger.info(f"{makefile} already passes the Yosys library")
        else:
            upgrades[makefile] = makefile_text

    for path in upgrades:
        backup = path.with_name(f"{path.name}.bak")
        if backup.exists():
            raise ProjectUpgradeError(
                f"{backup} already exists; move it away before upgrading {path}"
            )

    project_lib = project_dir / "yosys"
    copies: dict[Path, Path] = {}
    differing: list[Path] = []
    for source in sorted(PACKAGED_YOSYS_LIB.rglob("*")):
        if not source.is_file():
            continue
        target = project_lib / source.relative_to(PACKAGED_YOSYS_LIB)
        if not target.exists():
            copies[source] = target
        elif not filecmp.cmp(source, target, shallow=False):
            differing.append(target)
    if differing:
        listed = "\n".join(str(path) for path in differing)
        raise ProjectUpgradeError(
            f"These files differ from the library packaged at {PACKAGED_YOSYS_LIB}:\n"
            f"{listed}\nMove them out of {project_lib} before upgrading, then port "
            "your changes onto the copies the upgrade writes."
        )

    for source, target in copies.items():
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        logger.info(f"Copied {target}")

    for path, text in upgrades.items():
        backup = path.with_name(f"{path.name}.bak")
        shutil.copy2(path, backup)
        path.write_text(text)
        logger.info(
            f"Added the Yosys library to the synthesis invocation of {path}; "
            f"the original is kept as {backup}"
        )


class _BelCell(NamedTuple):
    """A cell with a `BEL` attribute and where Yosys says its instance starts."""

    module: str
    name: str
    bel: str
    line: int
    column: int


def _bel_renames(fabric: Fabric) -> dict[str, str]:
    """Map each top-left BEL name of `fabric` to its bottom-left name.

    A supertile BEL is named after its master tile, the easternmost tile of the
    southernmost row under either origin, so every BEL keeps its tile and letter
    and only the row index is mirrored.

    Parameters
    ----------
    fabric : Fabric
        The project fabric.

    Returns
    -------
    dict[str, str]
        New `X{x}Y{y}.{letter}` name of each BEL keyed by its old name.
    """
    _, bels, _, _, _ = gen_nextpnr_model(fabric)
    renames: dict[str, str] = {}
    for line in bels.splitlines():
        if line.startswith("#"):
            continue
        site, x_field, y_field, letter = line.split(",")[:4]
        old_y = fabric.number_of_rows - 1 - int(y_field.removeprefix("Y"))
        renames[f"{x_field}Y{old_y}.{letter}"] = f"{site}.{letter}"
    return renames


def _bel_cells(source: Path, *, include_dir: Path) -> list[_BelCell]:
    """List the cells of `source` that carry a `BEL` attribute, read by Yosys.

    Parameters
    ----------
    source : Path
        Verilog or SystemVerilog file.
    include_dir : Path
        Directory searched for `include` files.

    Returns
    -------
    list[_BelCell]
        The constrained cells.

    Raises
    ------
    ProjectUpgradeError
        If Yosys cannot read `source`, or a constrained cell is written in an
        included file.
    """
    sv_flag = " -sv" if source.suffix == ".sv" else ""
    with TemporaryDirectory() as scratch:
        netlist = Path(scratch) / "netlist.json"
        try:
            YosysTool.run(
                [
                    "-q",
                    "-p",
                    f'read_verilog{sv_flag} -I "{include_dir}" "{source}"; '
                    f'write_json "{netlist}"',
                ]
            )
        except RuntimeError as e:
            raise ProjectUpgradeError(f"Yosys cannot read {source}: {e}") from e
        modules = json.loads(netlist.read_text())["modules"]
    cells: list[_BelCell] = []
    for module_name, module_json in modules.items():
        for cell_name, cell in YosysModule.from_json(module_json).cells.items():
            if "BEL" not in cell.attributes:
                continue
            src_file, _, span = str(cell.attributes["src"]).rpartition(":")
            if Path(src_file) != source:
                raise ProjectUpgradeError(
                    f"{source}: cell {cell_name} is written in {src_file}; move its "
                    "BEL attribute into the design file to migrate it"
                )
            start = span.partition("-")[0]
            line, _, column = start.partition(".")
            cells.append(
                _BelCell(
                    module=module_name,
                    name=cell_name,
                    bel=str(cell.attributes["BEL"]),
                    line=int(line),
                    column=int(column),
                )
            )
    return cells


def _renamed_bel_text(
    text: str, *, cells: list[_BelCell], renames: dict[str, str], source: Path
) -> str:
    """Return `text` with the `BEL` value of each of `cells` renamed.

    Each value is the nearest quoted occurrence before the cell's instance.

    Parameters
    ----------
    text : str
        Content of `source`.
    cells : list[_BelCell]
        The constrained cells of `source`.
    renames : dict[str, str]
        New BEL name keyed by old BEL name.
    source : Path
        File the text comes from, named in errors.

    Returns
    -------
    str
        The rewritten text.

    Raises
    ------
    ProjectUpgradeError
        If an attribute value cannot be found before its instance.
    """
    line_starts = [0]
    line_starts.extend(i + 1 for i, char in enumerate(text) if char == "\n")
    edits: dict[int, tuple[str, str]] = {}
    for cell in cells:
        old_value = f'"{cell.bel}"'
        instance_start = line_starts[cell.line - 1] + cell.column - 1
        offset = text.rfind(old_value, 0, instance_start)
        if offset < 0:
            raise ProjectUpgradeError(
                f"{source}:{cell.line}: no {old_value} before instance {cell.name}"
            )
        edits[offset] = (old_value, f'"{renames[cell.bel]}"')
    for offset in sorted(edits, reverse=True):
        old_value, new_value = edits[offset]
        text = text[:offset] + new_value + text[offset + len(old_value) :]
    return text


def upgrade_to_bottom_left_origin(project_dir: Path) -> None:
    """Move the user designs of a project to the bottom-left tile coordinates.

    Renames every `BEL="X{x}Y{y}.{letter}"` cell attribute in the Verilog and
    SystemVerilog files under `user_design/` of a project created before
    `BOTTOM_LEFT_ORIGIN_VERSION`, keeping each original as `<file>.bak`. Every
    file is re-read by Yosys and checked before the first write.

    Parameters
    ----------
    project_dir : Path
        Root of the FABulous project.

    Raises
    ------
    ProjectUpgradeError
        If the project sets no `FAB_PROJ_VERSION`, has no `user_design/`, Yosys cannot
        read a design, a `BEL` names no BEL of the fabric, a rewrite does not
        read back as expected, or a `.bak` file to be written already exists.
    """
    env_file = project_dir / ".FABulous" / ".env"
    project_version = dotenv_values(env_file).get("FAB_PROJ_VERSION")
    if project_version is None:
        raise ProjectUpgradeError(f"{env_file} sets no FAB_PROJ_VERSION")
    if Version(project_version).release >= BOTTOM_LEFT_ORIGIN_VERSION.release:
        logger.info(f"{project_dir} already uses the bottom-left origin")
        return
    user_design = project_dir / "user_design"
    if not user_design.is_dir():
        raise ProjectUpgradeError(f"{user_design} not found")

    fabric_csv = project_dir / "fabric.csv"
    renames = _bel_renames(parse_fabric_csv(fabric_csv))

    rewrites: dict[Path, str] = {}
    sources = sorted([*user_design.rglob("*.v"), *user_design.rglob("*.sv")])
    for source in sources:
        with source.open(newline="") as design:
            text = design.read()
        if "BEL" not in text and "`include" not in text:
            continue
        cells = _bel_cells(source, include_dir=source.parent)
        if not cells:
            continue
        unknown = sorted({cell.bel for cell in cells} - renames.keys())
        if unknown:
            raise ProjectUpgradeError(
                f"{source}: {unknown} name no BEL of the fabric in {fabric_csv}"
            )
        rewritten = _renamed_bel_text(text, cells=cells, renames=renames, source=source)
        with TemporaryDirectory() as scratch:
            candidate = Path(scratch) / source.name
            with candidate.open("w", newline="") as design:
                design.write(rewritten)
            read_back = {
                (cell.module, cell.name): cell.bel
                for cell in _bel_cells(candidate, include_dir=source.parent)
            }
        expected = {(cell.module, cell.name): renames[cell.bel] for cell in cells}
        if read_back != expected:
            raise ProjectUpgradeError(
                f"{source}: the rewritten BEL attributes read back as {read_back}, "
                f"expected {expected}"
            )
        rewrites[source] = rewritten

    for path in rewrites:
        backup = path.with_name(f"{path.name}.bak")
        if backup.exists():
            raise ProjectUpgradeError(
                f"{backup} already exists; move it away before upgrading {path}"
            )

    for path, text in rewrites.items():
        backup = path.with_name(f"{path.name}.bak")
        shutil.copy2(path, backup)
        with path.open("w", newline="") as design:
            design.write(text)
        logger.info(
            f"Moved the BEL constraints of {path} to the bottom-left origin; the "
            f"original is kept as {backup}"
        )
    logger.warning(
        f"Regenerate the fabric of {project_dir} before compiling a design: its "
        "nextpnr model and bitstream spec still use the top-left origin."
    )
