"""Test module for YosysJson class and related components using pytest.

This module provides comprehensive tests for the Yosys JSON parser, including parsing of
different HDL formats and netlist analysis methods.
"""

import json
from pathlib import Path

import pytest
import pytest_mock

from fabulous.custom_exception import InvalidFileTypeError
from fabulous.fabric_definition.yosys_obj import YosysJson
from fabulous.tools.tool import _check_version_once


def setup_mocks(
    monkeypatch: pytest.MonkeyPatch, json_data: dict, tmp_path: Path
) -> None:
    """Set up mocks."""
    monkeypatch.setattr(
        "subprocess.run",
        lambda *args, **kwargs: type(  # noqa: ARG005
            "MockResult",
            (),
            {"stdout": "mock output", "stderr": "", "returncode": 0},
        )(),
    )
    monkeypatch.setattr("json.load", lambda _: json_data)

    def mock_open_func(*_args: object, **_kwargs: object) -> object:
        return type(
            "MockFile",
            (),
            {
                "__enter__": lambda self: self,
                "__exit__": lambda _, *_args: None,
                "read": lambda _: "{}",
            },
        )()

    monkeypatch.setattr("builtins.open", mock_open_func)

    # Ensure FABulousSettings validation passes by providing a models pack.
    # Use tmp_path (pytest-isolated per-test dir) to avoid collisions between
    # concurrent test workers or users sharing the same machine.
    tmp_mp = tmp_path / "models_pack.v"
    tmp_mp.write_text("// test models pack\n")
    monkeypatch.setenv("FAB_MODELS_PACK", str(tmp_mp))


@pytest.mark.parametrize(
    ("suffix", "set_env", "json_text", "vhdl_text", "steps", "yosys_reads"),
    [
        pytest.param(
            ".vhdl",
            {"FAB_PROJ_LANG": "VHDL"},
            '{"creator": "Yosys", "modules": {"test": {"attributes": {}, '
            '"ports": {}, "cells": {}, "netnames": {}}}}',
            "entity test is end entity;",
            ["ghdl --synth", "yosys"],
            'read_verilog -sv "{dir}/file.v"',
            id="vhdl",
        ),
        pytest.param(
            ".sv",
            {},
            '{"creator": "Yosys", "modules": {}}',
            None,
            ["yosys"],
            'read_verilog -sv "{dir}/file.sv"',
            id="sv",
        ),
        pytest.param(
            ".v",
            {},
            '{"creator": "Yosys", "modules": {}}',
            None,
            ["yosys"],
            'read_verilog -sv "{dir}/file.v"',
            id="v",
        ),
    ],
)
def test_yosys_json_initialization_parametric(
    mocker: pytest_mock.MockerFixture,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    suffix: str,
    set_env: dict[str, str],
    json_text: str,
    vhdl_text: str | None,
    steps: list[str],
    yosys_reads: str,
) -> None:
    """VHDL is elaborated by GHDL before Yosys reads it; Verilog goes straight in."""
    _check_version_once.cache_clear()
    m = mocker.patch(
        "subprocess.run",
        return_value=type(
            "MockResult",
            (),
            {"stdout": "mock output", "stderr": "", "returncode": 0},
        )(),
    )
    for k, v in set_env.items():
        monkeypatch.setenv(k, v)
    mp = tmp_path / ("models_pack.vhdl" if suffix == ".vhdl" else "models_pack.v")
    mp.write_text("// dummy models pack\n")
    monkeypatch.setenv("FAB_MODELS_PACK", str(mp))
    (tmp_path / "file.json").write_text(json_text)
    src = tmp_path / f"file{suffix}"
    src.write_text(vhdl_text or "")

    result = YosysJson(src)

    commands = [" ".join(map(str, c.args[0])) for c in m.call_args_list]
    synthesis = [
        "ghdl --synth" if "--synth" in c else "yosys"
        for c in commands
        if "--synth" in c or "write_json" in c
    ]
    assert synthesis == steps
    [yosys] = [c for c in commands if "write_json" in c]
    assert yosys_reads.format(dir=tmp_path) in yosys
    assert result.creator == "Yosys"
    assert set(result.modules) == set(json.loads(json_text)["modules"])


@pytest.mark.parametrize(
    ("create", "error", "match"),
    [
        pytest.param(False, FileNotFoundError, "does not exist", id="missing"),
        pytest.param(True, InvalidFileTypeError, "Unsupported HDL file type", id="txt"),
    ],
)
def test_yosys_json_rejects_file(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    create: bool,
    error: type[Exception],
    match: str,
) -> None:
    """A missing file or a file that is not HDL is rejected."""
    setup_mocks(monkeypatch, {}, tmp_path)
    fake_path = tmp_path / "file.txt"
    if create:
        fake_path.touch()
    with pytest.raises(error, match=match):
        YosysJson(fake_path)


def _module(attributes: dict[str, int], cells: dict | None = None) -> dict:
    """Return a Yosys JSON module with the given attributes and cells."""
    return {
        "attributes": attributes,
        "parameter_default_values": {},
        "ports": {},
        "cells": cells or {},
        "memories": {},
        "netnames": {},
    }


def _load(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, modules: dict) -> YosysJson:
    """Build a YosysJson for a Verilog file whose JSON holds `modules`."""
    json_data = {"creator": "Yosys 0.33", "modules": modules, "models": {}}
    setup_mocks(monkeypatch, json_data, tmp_path)
    fake_path = tmp_path / "test_file.v"
    fake_path.touch()
    fake_path.with_suffix(".json").touch()
    return YosysJson(fake_path)


@pytest.mark.parametrize(
    ("attributes", "expected"),
    [
        pytest.param({"module1": {"top": 1}}, "module1", id="top"),
        pytest.param(
            {"blackbox_mod": {"blackbox": 1}}, "blackbox_mod", id="blackbox-fallback"
        ),
        pytest.param(
            {"blackbox_mod": {"blackbox": 1}, "top_mod": {"top": 1}},
            "top_mod",
            id="prefers-top-over-blackbox",
        ),
    ],
)
def test_get_top_module(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    attributes: dict[str, dict[str, int]],
    expected: str,
) -> None:
    """A top module is found, falling back to a blackbox module."""
    modules = {name: _module(attrs) for name, attrs in attributes.items()}
    yosys_json = _load(monkeypatch, tmp_path, modules)

    module_name, module = yosys_json.get_top_module()

    assert module_name == expected
    assert module.attributes == attributes[expected]


def test_get_top_module_no_top(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Without a top or blackbox module there is no top module."""
    yosys_json = _load(monkeypatch, tmp_path, {"module1": _module({})})
    with pytest.raises(ValueError, match="No top module found"):
        yosys_json.get_top_module()


def test_get_net_port_src_sinks(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Test get_net_port_src_sinks method."""
    dff = {
        "hide_name": "",
        "attributes": {},
        "parameters": {},
        "type": "DFF",
        "port_directions": {"A": "input", "Y": "output"},
    }
    cells = {
        "A": {**dff, "connections": {"A": [1], "Y": [2]}},
        "B": {**dff, "connections": {"A": [2], "Y": [3]}},
    }
    yosys_json = _load(monkeypatch, tmp_path, {"module1": _module({}, cells)})

    assert yosys_json.get_net_port_src_sinks(2) == (("A", "Y"), [("B", "A")])
