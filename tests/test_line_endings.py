"""Tests verifying FABulous emits deterministic Unix LF line endings across all OSes."""

import ast
from pathlib import Path

from fabulous.fabric_definition.configmem import ConfigMem
from fabulous.fabric_definition.switch_matrix import SwitchMatrix
from fabulous.fabric_generator.code_generator.code_generator_verilog import (
    VerilogCodeGenerator,
)
from fabulous.fabulous_repl.fabulous_repl import FABulousREPL
from fabulous.fabulous_repl.helper import write_pnr_model
from fabulous.geometry_generator.fabric_geometry import FabricGeometry
from tests.conftest import make_empty_tile, make_fabric_from_grid, run_cmd

REPO_ROOT = Path(__file__).resolve().parent.parent
SOURCE_DIRS = (
    REPO_ROOT / "fabulous",
    REPO_ROOT / "librelane_plugin_fabulous",
)
ARCHIVE_OPEN_MODULES = frozenset({"tarfile", "gzip", "bz2", "lzma"})
CSV_WRITER_NAMES = frozenset({"writer", "DictWriter"})
WRITE_MODE_FLAGS = frozenset({"w", "a", "x", "+"})
BINARY_SNIFF_BYTES = 4096


def _const_str(node: ast.expr | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _get_kwarg(call: ast.Call, name: str) -> ast.expr | None:
    for kw in call.keywords:
        if kw.arg == name:
            return kw.value
    return None


def _csv_writer_aliases(tree: ast.AST) -> set[str]:
    aliases: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "csv":
            for alias in node.names:
                if alias.name in CSV_WRITER_NAMES:
                    aliases.add(alias.asname or alias.name)
    return aliases


def _is_csv_writer_call(call: ast.Call, aliases: set[str]) -> bool:
    func = call.func
    if isinstance(func, ast.Attribute) and func.attr in CSV_WRITER_NAMES:
        return True
    return isinstance(func, ast.Name) and func.id in aliases


def _is_text_write_open(call: ast.Call) -> bool:
    func = call.func
    if isinstance(func, ast.Attribute):
        if func.attr != "open":
            return False
        if isinstance(func.value, ast.Name) and func.value.id in ARCHIVE_OPEN_MODULES:
            return False
        mode_node = _get_kwarg(call, "mode") or (call.args[0] if call.args else None)
    elif isinstance(func, ast.Name) and func.id == "open":
        mode_node = _get_kwarg(call, "mode") or (
            call.args[1] if len(call.args) >= 2 else None
        )
    else:
        return False

    mode = _const_str(mode_node)
    if mode is None:
        return False
    return (
        any(ch in mode for ch in WRITE_MODE_FLAGS)
        and "b" not in mode
        and not mode.startswith("r:")
    )


# Return AST node IDs of open(...) calls whose file handle feeds csv.writer.
def _csv_opened_call_ids(tree: ast.AST, aliases: set[str]) -> set[int]:
    csv_open_ids: set[int] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.With):
            continue
        csv_handle_names: set[str] = set()
        for stmt in node.body:
            for inner in ast.walk(stmt):
                if isinstance(inner, ast.Call) and _is_csv_writer_call(inner, aliases):
                    handle_node = (
                        inner.args[0] if inner.args else _get_kwarg(inner, "f")
                    )
                    if isinstance(handle_node, ast.Name):
                        csv_handle_names.add(handle_node.id)
        if not csv_handle_names:
            continue
        for item in node.items:
            if (
                isinstance(item.context_expr, ast.Call)
                and isinstance(item.optional_vars, ast.Name)
                and item.optional_vars.id in csv_handle_names
            ):
                csv_open_ids.add(id(item.context_expr))
    return csv_open_ids


def _iter_source_files() -> list[Path]:
    files: list[Path] = []
    for base in SOURCE_DIRS:
        if base.exists():
            files.extend(sorted(base.rglob("*.py")))
    return files


def test_config_mem_to_csv_uses_lf(tmp_path: Path) -> None:
    path = tmp_path / "T_ConfigMem.csv"
    ConfigMem.default(
        config_bits=12, frame_bits_per_row=8, max_frames_per_col=2, source=path
    ).to_csv()
    raw = path.read_bytes()
    assert b"\n" in raw
    assert b"\r" not in raw


def test_switch_matrix_writers_use_lf(tmp_path: Path) -> None:
    sm = SwitchMatrix(
        matrix_file=tmp_path / "T_switch_matrix.csv",
        connections={"OUT0": ["IN0", "IN1"], "OUT1": ["IN1"]},
    )
    csv_path = tmp_path / "T_switch_matrix.csv"
    list_path = tmp_path / "T_switch_matrix.list"
    sm.to_csv_file(csv_path, "T")
    sm.to_list_file(list_path)

    for path in (csv_path, list_path):
        raw = path.read_bytes()
        assert b"\n" in raw
        assert b"\r" not in raw


def test_fabric_geometry_save_to_csv_uses_lf(tmp_path: Path) -> None:
    fabric = make_fabric_from_grid(
        [[make_empty_tile("T0", config_bits=4)]], fabric_dir=tmp_path
    )
    out_path = tmp_path / "eFPGA_geometry.csv"
    FabricGeometry(fabric).save_to_csv(out_path)

    raw = out_path.read_bytes()
    assert b"\n" in raw
    assert b"\r" not in raw


def test_code_generator_write_to_file_uses_lf(tmp_path: Path) -> None:
    out_path = tmp_path / "sample.v"
    writer = VerilogCodeGenerator()
    writer.out_file_name = out_path
    writer.add_header("sample")
    writer.add_header_end("sample")
    writer.add_design_description_end()
    writer.write_to_file()

    raw = out_path.read_bytes()
    assert b"\n" in raw
    assert b"\r" not in raw


def test_write_pnr_model_uses_lf(tmp_path: Path) -> None:
    write_pnr_model({"pips.txt": "a,b\nc,d\n", "bel.txt": "x\ny\n"}, tmp_path)
    for name in ("pips.txt", "bel.txt"):
        raw = (tmp_path / name).read_bytes()
        assert b"\n" in raw
        assert b"\r" not in raw


def test_run_fab_emits_only_lf_files(cli: FABulousREPL) -> None:
    run_cmd(cli, "run_fab")

    project_dir = cli.project_dir
    bitstream_spec_csv = project_dir / ".FABulous" / "bitStreamSpec.csv"
    geometry_csv = project_dir / f"{cli.fabulous_api.fabric.name}_geometry.csv"
    config_mem_csvs = sorted(project_dir.rglob("*_ConfigMem.csv"))

    assert bitstream_spec_csv.is_file()
    assert geometry_csv.is_file()
    assert config_mem_csvs

    crlf_files: list[str] = []
    for path in sorted(project_dir.rglob("*")):
        if not path.is_file():
            continue
        raw = path.read_bytes()
        if b"\x00" in raw[:BINARY_SNIFF_BYTES]:
            continue
        if b"\r" in raw:
            crlf_files.append(path.relative_to(project_dir).as_posix())

    assert not crlf_files, (
        "Generated project files must use LF line endings, found CR in:\n"
        + "\n".join(f"  - {p}" for p in crlf_files)
    )


def test_csv_writers_specify_lf_lineterminator() -> None:
    violations: list[str] = []
    for py_file in _iter_source_files():
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        aliases = _csv_writer_aliases(tree)
        rel = py_file.relative_to(REPO_ROOT).as_posix()
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and _is_csv_writer_call(node, aliases):
                lt = _const_str(_get_kwarg(node, "lineterminator"))
                if lt != "\n":
                    violations.append(
                        f"{rel}:{node.lineno}: csv writer must pass "
                        f'lineterminator="\\n" (got {lt!r})'
                    )

    assert not violations, (
        "CSV writers default to CRLF on all platforms unless "
        'lineterminator="\\n" is set:\n' + "\n".join(f"  - {v}" for v in violations)
    )


def test_text_file_writes_specify_lf_newline() -> None:
    violations: list[str] = []
    for py_file in _iter_source_files():
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        aliases = _csv_writer_aliases(tree)
        csv_open_ids = _csv_opened_call_ids(tree, aliases)
        rel = py_file.relative_to(REPO_ROOT).as_posix()

        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue

            if _is_text_write_open(node):
                nl = _const_str(_get_kwarg(node, "newline"))
                expected = "" if id(node) in csv_open_ids else "\n"
                if nl != expected:
                    violations.append(
                        f"{rel}:{node.lineno}: {ast.unparse(node)} must pass "
                        f"newline={expected!r} (got {nl!r})"
                    )
            elif (
                isinstance(node.func, ast.Attribute) and node.func.attr == "write_text"
            ):
                nl = _const_str(_get_kwarg(node, "newline"))
                if nl != "\n":
                    violations.append(
                        f"{rel}:{node.lineno}: write_text() must pass "
                        f'newline="\\n" (got {nl!r})'
                    )

    assert not violations, (
        "Text file writes must pass explicit LF newline settings so Windows "
        "produces byte-identical LF output:\n"
        + "\n".join(f"  - {v}" for v in violations)
    )
