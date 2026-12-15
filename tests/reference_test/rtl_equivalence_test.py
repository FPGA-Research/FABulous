"""Yosys equivalence of regenerated reference-project RTL.

A project opts in with `rtl_equivalence: true` in the reference projects config.
`reference_projects_test.py` then leaves its RTL out of the text diff, and this
module proves the regenerated RTL equivalent to the reference instead.
"""

import shutil
from pathlib import Path

import pytest

from fabulous.fabric_definition.define import HDLType
from fabulous.fabulous_settings import get_context
from tests.equivalence import (
    Design,
    EquivalenceFailure,
    parse_project,
    prove_modules,
)
from tests.reference_test.helpers import generate_project
from tests.reference_test.reference_projects_test import (
    ReferenceProject,
    load_reference_projects_config,
)


def pytest_generate_tests(metafunc: pytest.Metafunc) -> None:
    """Parametrise over the active projects that set `rtl_equivalence`."""
    from tests.reference_test.conftest import _session_config

    assert _session_config.projects_conf is not None
    projects = [
        project
        for project in load_reference_projects_config(_session_config.projects_conf)
        if project.rtl_equivalence and project.skip_reason is None
    ]
    metafunc.parametrize("ref_project", projects, ids=[p.name for p in projects])


def check_rtl_equivalence(
    gold: Design,
    regenerated: Path,
    models_pack: Path,
    language: HDLType,
    top: str,
    work_dir: Path,
) -> list[EquivalenceFailure]:
    """Check the fabric RTL of `regenerated` against `gold` module by module.

    Each side is elaborated with only its own models pack. The module sets, the
    ports of `(* blackbox *)` stubs and the per-module instance maps are compared
    directly, and yosys proves every other module equivalent.

    Parameters
    ----------
    gold : Design
        The parsed reference project.
    regenerated : Path
        Project directory holding the freshly generated RTL.
    models_pack : Path
        Models pack path relative to the `regenerated` directory.
    language : HDLType
        HDL of both sides. GHDL synthesises VHDL to Verilog first.
    top : str
        Fabric top module, `<fabric>_top`.
    work_dir : Path
        Existing directory for yosys scripts, logs and the parsed design.

    Returns
    -------
    list[EquivalenceFailure]
        One entry per differing module; empty when the projects are equivalent.

    Raises
    ------
    ValueError
        If the reference project contains no project modules to check.
    """
    gate = parse_project(
        project=regenerated,
        models_pack=regenerated / models_pack,
        language=language,
        top=top,
        work_dir=work_dir,
        tag="gate",
    )

    failures = [
        EquivalenceFailure(module=m, reason="missing in regenerated", detail="")
        for m in sorted(gold.project_modules - gate.project_modules)
    ] + [
        EquivalenceFailure(module=m, reason="extra in regenerated", detail="")
        for m in sorted(gate.project_modules - gold.project_modules)
    ]

    proved: list[str] = []
    for module in sorted(gold.project_modules & gate.project_modules):
        is_hard_macro_stub = "blackbox" in gold.modules[module]["attributes"]
        if is_hard_macro_stub:
            if gold.modules[module]["ports"] != gate.modules[module]["ports"]:
                failures.append(
                    EquivalenceFailure(
                        module=module, reason="blackbox ports differ", detail=""
                    )
                )
            continue
        proved.append(module)

    if not proved:
        raise ValueError(f"The reference of {regenerated} has no project modules.")
    return failures + prove_modules(gold, gate, proved, work_dir)


def test_rtl_equivalence(
    ref_project: ReferenceProject,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The regenerated fabric RTL of `ref_project` is equivalent to the reference."""
    regenerated = tmp_path / ref_project.path.name
    shutil.copytree(ref_project.path, regenerated, symlinks=True)
    cli = generate_project(
        regenerated,
        ref_project.language,
        caplog,
        monkeypatch,
        pre_fab_commands=ref_project.pre_fab_commands,
        fab_commands=ref_project.fab_commands,
    )

    models_pack = get_context().models_pack
    assert models_pack is not None, f"No models pack configured for {ref_project.name}"
    models_pack = models_pack.relative_to(regenerated)
    top = f"{cli.fabulous_api.fabric.name}_top"
    work_dir = tmp_path / "equivalence"
    work_dir.mkdir()
    failures = check_rtl_equivalence(
        gold=parse_project(
            project=ref_project.path,
            models_pack=ref_project.path / models_pack,
            language=ref_project.language,
            top=top,
            work_dir=work_dir,
            tag="gold",
        ),
        regenerated=regenerated,
        models_pack=models_pack,
        language=ref_project.language,
        top=top,
        work_dir=work_dir,
    )
    if failures:
        report = "\n".join(
            f"  {f.module}: {f.reason}" + (f": {f.detail}" if f.detail else "")
            for f in failures
        )
        pytest.fail(
            f"RTL of {ref_project.name} is not equivalent to the reference in "
            f"{len(failures)} modules:\n{report}"
        )
