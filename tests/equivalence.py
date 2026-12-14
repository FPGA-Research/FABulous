"""Hierarchical yosys equivalence checking of generated fabric RTL.

Yosys proves each project module equivalent on its own, since a text diff fails on
cosmetic changes and a flattened proof of the whole fabric runs out of memory.
`expose -evert` cuts the project-module instances inside each module, whose own
proofs cover them. Models-pack cells are inlined.

`expose -evert` drops the type of each instance it cuts, so the instance types and
parameters are compared separately. Instance names must therefore match between the
two sides.

`parse_project` reads VHDL through `ghdl --synth --out=verilog`, because the yosys
GHDL plugin rejects the `ConfigFSM` reset process in the current VHDL reference
projects. GHDL drops the latch enable in that Verilog, so this route checks the
config latches as plain connections.
"""

import atexit
import hashlib
import json
import os
import shutil
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from filelock import FileLock
from jinja2 import Environment, FileSystemLoader, StrictUndefined

from fabulous.fabric_definition.define import HDLType
from fabulous.tools.ghdl import GhdlTool
from fabulous.tools.yosys import YosysTool

VERILOG_SUFFIXES = (".v", ".sv")
VHDL_SUFFIXES = (".vhd", ".vhdl")
GHDL_ANALYSIS_FLAGS = ("--std=08", "-fsynopsys")
GHDL_FLAGS = (*GHDL_ANALYSIS_FLAGS, "--latches")
GENERATED_RTL_DIRS = ("Tile", "Fabric")
YOSYS_SCRIPT_TEMPLATES = Environment(
    loader=FileSystemLoader(Path(__file__).parent / "templates"),
    undefined=StrictUndefined,
    trim_blocks=True,
    lstrip_blocks=True,
    keep_trailing_newline=True,
)


@dataclass(frozen=True)
class EquivalenceFailure:
    """One module or instance that differs between the two sides of a check.

    Attributes
    ----------
    module : str
        Yosys module name, including any `$paramod` prefix.
    reason : str
        Failure class, such as `not equivalent` or `missing in regenerated`.
    detail : str
        The last yosys error line with its log path, or the differing instance
        names.
    """

    module: str
    reason: str
    detail: str


@dataclass(frozen=True)
class Design:
    """A project elaborated into RTLIL, its yosys JSON modules and non-pack names."""

    rtlil: Path
    modules: dict[str, Any]
    project_modules: set[str]


def run_yosys_script(script: Path, template: str, **context: object) -> None:
    """Render `template` from `tests/templates` into `script` and run it in yosys.

    The yosys log lands next to `script` with a `.log` suffix. A variable missing
    from `context` raises `jinja2.UndefinedError`, and a failing yosys run raises
    `RuntimeError`.
    """
    script.write_text(YOSYS_SCRIPT_TEMPLATES.get_template(template).render(**context))
    YosysTool.run(args=["-q", "-l", str(script.with_suffix(".log")), str(script)])


def fabric_files(
    project: Path, models_pack: Path, suffixes: tuple[str, ...]
) -> list[Path]:
    """Return the fabric RTL files of `project` with `suffixes`, pack excluded."""
    return [
        path
        for directory in GENERATED_RTL_DIRS
        for path in sorted((project / directory).rglob("*"))
        if path.suffix in suffixes and path != models_pack
    ]


_CACHE_LOCK = threading.Lock()
_UNIQUE_SOURCES_CACHE: dict[str, dict[str, Any]] = {}
_VHDL_PACK_PREFIXES_CACHE: dict[str, tuple[str, ...]] = {}


def _write_json_atomic(dest: Path, payload: object) -> None:
    """Write JSON atomically so concurrent processes never read partial files."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(payload), encoding="utf-8")
    tmp.replace(dest)


def unique_sources(files: list[Path], work_dir: Path) -> list[Path]:
    """Drop every file that only repeats modules an earlier file defines.

    Tile directories carry their own copies of shared BEL sources such as
    `Config_access.v`. A file is dropped when an earlier file already defines all of
    its modules identically, ignoring `src` attributes. Techmap rule files are
    dropped too.

    Parameters
    ----------
    files : list[Path]
        Verilog files in read order.
    work_dir : Path
        Directory for the per-file yosys script, log and JSON.

    Returns
    -------
    list[Path]
        Files to read, in read order.

    Raises
    ------
    ValueError
        If a file redefines a module differently.
    """
    work_dir.mkdir(parents=True, exist_ok=True)
    yosys_exe = str(YosysTool.executable())
    disk_cache_dir = _equivalence_cache_root() / "unique_sources"

    # Drop exact byte-identical duplicates (such as shared BEL files copied into
    # multiple tile directories) and look up already-parsed files by content hash.
    deduped_entries: list[tuple[Path, str]] = []
    seen_hashes: set[str] = set()
    missing_netlists: list[tuple[Path, Path, str]] = []

    for path in files:
        content = path.read_bytes()
        digest = hashlib.sha256(f"{yosys_exe}\0".encode() + content).hexdigest()
        if digest in seen_hashes:
            continue
        seen_hashes.add(digest)
        deduped_entries.append((path, digest))

        with _CACHE_LOCK:
            in_mem = digest in _UNIQUE_SOURCES_CACHE
        if not in_mem:
            disk_file = disk_cache_dir / f"{digest}.json"
            if disk_file.is_file():
                loaded = json.loads(disk_file.read_text(encoding="utf-8"))
                with _CACHE_LOCK:
                    _UNIQUE_SOURCES_CACHE[digest] = loaded
            else:
                missing_netlists.append(
                    (
                        path,
                        work_dir / f"source_{len(missing_netlists):03d}.json",
                        digest,
                    )
                )

    if missing_netlists:
        run_yosys_script(
            work_dir / "sources.ys",
            "unique_sources.ys.j2",
            sources=[(path, netlist) for path, netlist, _ in missing_netlists],
        )
        for _, netlist, digest in missing_netlists:
            defined = json.loads(netlist.read_text())["modules"]
            with _CACHE_LOCK:
                _UNIQUE_SOURCES_CACHE[digest] = defined
            _write_json_atomic(disk_cache_dir / f"{digest}.json", defined)

    definitions: dict[str, tuple[Path, Any]] = {}
    sources: list[Path] = []
    for path, digest in deduped_entries:
        with _CACHE_LOCK:
            defined = _UNIQUE_SOURCES_CACHE[digest]
        is_techmap_rule = any(
            name.removeprefix("\\").startswith("$") for name in defined
        )
        if is_techmap_rule:
            continue
        for name, body in defined.items():
            if name in definitions and definitions[name][1] != body:
                raise ValueError(
                    f"{path} redefines module {name} differently from "
                    f"{definitions[name][0]}; make the copies identical."
                )
        if new := defined.keys() - definitions.keys():
            sources.append(path)
            definitions.update({name: (path, defined[name]) for name in new})
    return sources


def vhdl_pack_prefixes(models_pack: Path, library: Path) -> tuple[str, ...]:
    """Return the module name prefixes GHDL gives the entities of a VHDL pack.

    GHDL names a module `<entity>_B<architecture>`, with generic values appended.
    Entity names are lower case, so `<entity>_B` matches no other entity's modules.
    """
    digest = hashlib.sha256(
        f"{GhdlTool.executable()}\0".encode() + models_pack.read_bytes()
    ).hexdigest()
    with _CACHE_LOCK:
        cached = _VHDL_PACK_PREFIXES_CACHE.get(digest)
    if cached is not None:
        return cached

    disk_file = _equivalence_cache_root() / "vhdl_pack_prefixes" / f"{digest}.json"
    if disk_file.is_file():
        cached = tuple(json.loads(disk_file.read_text(encoding="utf-8")))
        with _CACHE_LOCK:
            _VHDL_PACK_PREFIXES_CACHE[digest] = cached
        return cached

    entities = GhdlTool.analyze(
        files=[models_pack], workdir=library, flags=GHDL_ANALYSIS_FLAGS
    )
    prefixes = tuple(f"{entity}_B" for entity in entities)
    with _CACHE_LOCK:
        _VHDL_PACK_PREFIXES_CACHE[digest] = prefixes
    _write_json_atomic(disk_file, list(prefixes))
    return prefixes


def parse_project(
    project: Path,
    models_pack: Path,
    language: HDLType,
    top: str,
    work_dir: Path,
    tag: str,
) -> Design:
    """Elaborate `project` against its own models pack into RTLIL and yosys JSON.

    Every module the pack does not define counts as a project module. `top` names
    the fabric top entity GHDL synthesises a VHDL project from. Tile directories
    carry their own copies of shared files such as `Config_access.vhdl`, and GHDL
    keeps the last copy it analyses.
    """
    rtlil = work_dir / f"{tag}.il"
    netlist = work_dir / f"{tag}.json"
    source_dir = work_dir / f"{tag}_sources"
    source_dir.mkdir()
    match language:
        case HDLType.VERILOG | HDLType.SYSTEM_VERILOG:
            sources = unique_sources(
                [models_pack, *fabric_files(project, models_pack, VERILOG_SUFFIXES)],
                source_dir,
            )
        case HDLType.VHDL:
            pack_prefixes = vhdl_pack_prefixes(models_pack, source_dir / "pack")
            fabric_library = source_dir / "fabric"
            GhdlTool.analyze(
                files=[models_pack, *fabric_files(project, models_pack, VHDL_SUFFIXES)],
                workdir=fabric_library,
                flags=GHDL_ANALYSIS_FLAGS,
            )
            fabric = source_dir / "fabric.v"
            fabric.write_text(
                GhdlTool.synthesize_entity(
                    entity=top, workdir=fabric_library, flags=GHDL_FLAGS
                )
            )
            sources = [fabric]
    run_yosys_script(
        work_dir / f"{tag}_parse.ys",
        "parse_project.ys.j2",
        sources=sources,
        rtlil=rtlil,
        netlist=netlist,
    )
    modules: dict[str, Any] = json.loads(netlist.read_text())["modules"]
    match language:
        case HDLType.VERILOG | HDLType.SYSTEM_VERILOG:
            pack_src = f"{models_pack}:"
            project_modules = {
                name
                for name, module in modules.items()
                if not module["attributes"].get("src", "").startswith(pack_src)
            }
        case HDLType.VHDL:
            ghdl_anonymous_nets: dict[str, list[str]] = {}
            for module, body in modules.items():
                nets = [
                    net
                    for net in body["netnames"]
                    if (last := net.rsplit("_", 1)[-1])[0] == "n" and last[1:].isdigit()
                ]
                if nets:
                    ghdl_anonymous_nets[module] = nets
            run_yosys_script(
                work_dir / f"{tag}_hide.ys",
                "hide_ghdl_nets.ys.j2",
                anonymous_nets=ghdl_anonymous_nets,
                rtlil=rtlil,
                netlist=netlist,
            )
            modules = json.loads(netlist.read_text())["modules"]
            project_modules = {
                name for name in modules if not name.startswith(pack_prefixes)
            }
    return Design(rtlil=rtlil, modules=modules, project_modules=project_modules)


_GOLD_DESIGN_CACHE: dict[str, Design] = {}
_LOCAL_CACHE_ROOT: Path | None = None


def _equivalence_cache_root() -> Path:
    """Return the directory used to cache parsed reference designs."""
    global _LOCAL_CACHE_ROOT
    env_root = os.environ.get("FABULOUS_TEST_CACHE_DIR")
    if env_root:
        root = Path(env_root) / "equivalence_gold"
        root.mkdir(parents=True, exist_ok=True)
        return root
    if _LOCAL_CACHE_ROOT is None:
        tmp_dir = Path(tempfile.mkdtemp(prefix="fabulous_equiv_cache_"))
        atexit.register(shutil.rmtree, tmp_dir, True)
        _LOCAL_CACHE_ROOT = tmp_dir
    return _LOCAL_CACHE_ROOT


def _project_fingerprint(
    project: Path, models_pack: Path, language: HDLType, top: str
) -> str:
    """Hash the RTL sources and tool paths that determine `parse_project`'s output."""
    suffixes = VHDL_SUFFIXES if language == HDLType.VHDL else VERILOG_SUFFIXES
    hasher = hashlib.sha256()
    hasher.update(f"{language.value}\0{top}\0{YosysTool.executable()}\0".encode())
    if language == HDLType.VHDL:
        hasher.update(f"{GhdlTool.executable()}\0".encode())
    for path in [models_pack, *fabric_files(project, models_pack, suffixes)]:
        rel = path.relative_to(project).as_posix()
        hasher.update(f"{rel}\0".encode())
        hasher.update(path.read_bytes())
        hasher.update(b"\0")
    return hasher.hexdigest()


def parse_project_cached(
    project: Path,
    models_pack: Path,
    language: HDLType,
    top: str,
    tag: str = "gold",
) -> Design:
    """Return a cached `parse_project` result for an immutable reference project.

    Results are cached in-process and on disk under `FABULOUS_TEST_CACHE_DIR`
    (when set) so parallel pytest workers reuse the same elaborated RTLIL and
    JSON without re-running GHDL/Yosys.
    """
    key = _project_fingerprint(project, models_pack, language, top)
    if key in _GOLD_DESIGN_CACHE:
        return _GOLD_DESIGN_CACHE[key]

    entry_dir = _equivalence_cache_root() / key
    lock_path = entry_dir.with_suffix(".lock")
    rtlil_path = entry_dir / f"{tag}.il"
    meta_path = entry_dir / f"{tag}_meta.json"
    ready_path = entry_dir / ".ready"

    with FileLock(lock_path):
        if ready_path.is_file() and rtlil_path.is_file() and meta_path.is_file():
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            design = Design(
                rtlil=rtlil_path,
                modules=meta["modules"],
                project_modules=set(meta["project_modules"]),
            )
            _GOLD_DESIGN_CACHE[key] = design
            return design

        build_dir = entry_dir.with_name(f"{key}.build.{os.getpid()}")
        if build_dir.exists():
            shutil.rmtree(build_dir)
        build_dir.mkdir(parents=True, exist_ok=True)
        try:
            design = parse_project(
                project=project,
                models_pack=models_pack,
                language=language,
                top=top,
                work_dir=build_dir,
                tag=tag,
            )
            entry_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(design.rtlil, rtlil_path)
            meta_path.write_text(
                json.dumps(
                    {
                        "modules": design.modules,
                        "project_modules": sorted(design.project_modules),
                    }
                ),
                encoding="utf-8",
            )
            ready_path.touch()
        finally:
            shutil.rmtree(build_dir, ignore_errors=True)

    cached_design = Design(
        rtlil=rtlil_path,
        modules=design.modules,
        project_modules=design.project_modules,
    )
    _GOLD_DESIGN_CACHE[key] = cached_design
    return cached_design


def _strip_src_attributes(obj: object) -> object:
    """Recursively copy a Yosys JSON value without `src` attribute entries."""
    if isinstance(obj, dict):
        return {
            k: (
                {ak: av for ak, av in v.items() if ak != "src"}
                if k == "attributes" and isinstance(v, dict)
                else _strip_src_attributes(v)
            )
            for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [_strip_src_attributes(v) for v in obj]
    return obj


def _normalize_module(module_body: dict[str, Any]) -> dict[str, Any]:
    """Return `module_body` with `src` entries removed from `attributes` dicts."""
    cleaned = _strip_src_attributes(module_body)
    assert isinstance(cleaned, dict)
    return cleaned


def _module_cone_identical(
    gold: Design,
    gate: Design,
    module: str,
    normalized_gold: dict[str, dict[str, Any]],
    normalized_gate: dict[str, dict[str, Any]],
) -> bool:
    """Return True if `module` and every inlined non-project dependency match."""
    visited: set[str] = set()
    stack = [module]
    while stack:
        current = stack.pop()
        if current in visited:
            continue
        visited.add(current)

        in_gold = current in gold.modules
        in_gate = current in gate.modules
        if not in_gold and not in_gate:
            continue
        if in_gold != in_gate:
            return False

        gold_norm = normalized_gold.setdefault(
            current, _normalize_module(gold.modules[current])
        )
        gate_norm = normalized_gate.setdefault(
            current, _normalize_module(gate.modules[current])
        )
        if gold_norm != gate_norm:
            return False

        # Project-module children are cut by `expose -evert` and checked on
        # their own; only non-project (models-pack) dependencies are inlined.
        for cell in gold.modules[current]["cells"].values():
            cell_type = cell["type"]
            if cell_type not in gold.project_modules and cell_type not in visited:
                stack.append(cell_type)
    return True


def _check_module(
    module: str,
    children: list[str],
    reference: Design,
    regenerated: Design,
    script: Path,
) -> EquivalenceFailure | None:
    """Prove `module` equivalent, cutting at its project-module instances.

    Returns `None` when the proof holds, otherwise a failure carrying the last
    yosys error line.
    """
    try:
        run_yosys_script(
            script,
            "prove_module.ys.j2",
            module=module,
            children=children,
            sides=[("gold", reference.rtlil), ("gate", regenerated.rtlil)],
        )
    except RuntimeError:
        log = script.with_suffix(".log")
        errors = [line for line in log.read_text().splitlines() if "ERROR:" in line]
        return EquivalenceFailure(
            module=module, reason="not equivalent", detail=f"{errors[-1]} (log: {log})"
        )
    return None


def prove_modules(
    gold: Design, gate: Design, modules: list[str], work_dir: Path
) -> list[EquivalenceFailure]:
    """Compare the instance maps of `modules` and prove each module equivalent."""
    failures: list[EquivalenceFailure] = []
    jobs: list[tuple[str, list[str]]] = []
    normalized_gold: dict[str, dict[str, Any]] = {}
    normalized_gate: dict[str, dict[str, Any]] = {}
    for module in modules:
        gold_project_instances, gate_project_instances = (
            {
                name: (cell["type"], tuple(sorted(cell.get("parameters", {}).items())))
                for name, cell in design.modules[module]["cells"].items()
                if cell["type"] in design.project_modules
            }
            for design in (gold, gate)
        )
        instances_match = gold_project_instances == gate_project_instances
        if not instances_match:
            differing = sorted(
                name
                for name in gold_project_instances.keys()
                | gate_project_instances.keys()
                if gold_project_instances.get(name) != gate_project_instances.get(name)
            )
            failures.append(
                EquivalenceFailure(
                    module=module,
                    reason="instance type or parameters differ",
                    detail=", ".join(differing),
                )
            )
        elif _module_cone_identical(
            gold, gate, module, normalized_gold, normalized_gate
        ):
            continue
        jobs.append(
            (module, sorted({kind for kind, _ in gold_project_instances.values()}))
        )

    if not jobs:
        return failures

    with ThreadPoolExecutor(max_workers=min(len(jobs), os.cpu_count() or 1)) as pool:
        results = pool.map(
            lambda job: _check_module(
                module=job[1][0],
                children=job[1][1],
                reference=gold,
                regenerated=gate,
                script=work_dir / f"module_{job[0]:03d}.ys",
            ),
            enumerate(jobs),
        )
        failures += [result for result in results if result is not None]
    return failures
