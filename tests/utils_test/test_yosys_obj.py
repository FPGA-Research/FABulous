"""Test module for YosysJson class and related components using pytest.

This module provides comprehensive tests for the Yosys JSON parser, including parsing of
different HDL formats and netlist analysis methods.
"""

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
    (
        "suffix",
        "set_env",
        "json_text",
        "vhdl_text",
        "expected_calls",
        "expect_substrings",
    ),
    [
        (
            # One extra call: GHDL is asked for a version, unpinned Yosys is not.
            ".vhdl",
            {"FAB_PROJ_LANG": "VHDL"},
            '{"creator": "Yosys", "modules": {"test": {"attributes": {}, '
            '"ports": {}, "cells": {}, "netnames": {}}}}',
            "entity test is end entity;",
            3,
            [(0, "ghdl"), (1, "--synth"), (2, "read_verilog")],
        ),
        (
            ".sv",
            {},
            '{"creator": "Yosys", "modules": {}}',
            None,
            1,
            [(None, "read_verilog -sv")],
        ),
        (
            ".v",
            {},
            '{"creator": "Yosys", "modules": {}}',
            None,
            1,
            [(None, "read_verilog")],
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
    expected_calls: int,
    expect_substrings: list[tuple[int | None, str]],
) -> None:
    """Parametrized test for YosysJson initialization across HDL types."""
    # Mock external dependencies
    # No version is readable out of this stdout, so no version gate fires.
    _check_version_once.cache_clear()
    m = mocker.patch(
        "subprocess.run",
        return_value=type(
            "MockResult",
            (),
            {"stdout": "mock output", "stderr": "", "returncode": 0},
        )(),
    )

    # Apply environment if provided (e.g., force VHDL mode)
    for k, v in (set_env or {}).items():
        monkeypatch.setenv(k, v)

    # Provide a valid models pack path to satisfy FABulousSettings validation
    if suffix in {".vhd", ".vhdl"}:
        mp = tmp_path / "models_pack.vhdl"
    elif suffix == ".sv":
        mp = tmp_path / "models_pack.v"  # .v is acceptable for SystemVerilog projects
    else:
        mp = tmp_path / "models_pack.v"
    mp.write_text("// dummy models pack\n")
    monkeypatch.setenv("FAB_MODELS_PACK", str(mp))

    # Prepare files
    (tmp_path / "file.json").write_text(json_text)
    src = tmp_path / f"file{suffix}"
    if vhdl_text is not None:
        src.write_text(vhdl_text)
    else:
        src.touch()

    # Ensure companion json exists for .v as in original test
    src.with_suffix(".json").touch(exist_ok=True)

    # Run
    YosysJson(src)

    # Assertions
    assert m.call_count == expected_calls
    if expected_calls == 1:
        # Check any-call substrings against the single call args
        for _, needle in expect_substrings:
            assert needle in str(m.call_args)
    else:
        # Check indexed call substrings
        for idx, needle in expect_substrings:
            assert idx is not None
            assert needle in str(m.call_args_list[idx])


def test_yosys_json_file_not_exists(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Test YosysJson with unsupported file type."""
    setup_mocks(monkeypatch, {}, tmp_path)
    fake_path = tmp_path / "file.txt"
    with pytest.raises(FileNotFoundError, match="does not exist"):
        YosysJson(fake_path)


def test_yosys_json_unsupported_file_type(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Test YosysJson with unsupported file type."""
    setup_mocks(monkeypatch, {}, tmp_path)
    fake_path = tmp_path / "file.txt"
    fake_path.touch()
    with pytest.raises(InvalidFileTypeError, match="Unsupported HDL file type"):
        YosysJson(fake_path)


def test_get_top_module(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Test get_top_module method."""
    json_data = {
        "creator": "Yosys 0.33",
        "modules": {
            "module1": {
                "attributes": {"top": 1},
                "parameter_default_values": {},
                "ports": {},
                "cells": {},
                "memories": {},
                "netnames": {},
            }
        },
        "models": {},
    }

    setup_mocks(monkeypatch, json_data, tmp_path)
    fake_path = tmp_path / "test_file.v"
    fake_path.touch()
    fake_path.with_suffix(".json").touch()
    yosys_json = YosysJson(fake_path)
    module_name, top_module = yosys_json.get_top_module()

    assert "top" in top_module.attributes
    assert top_module.attributes["top"] == 1
    assert module_name == "module1"


def test_get_top_module_no_top(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Test get_top_module method."""
    json_data = {
        "creator": "Yosys 0.33",
        "modules": {
            "module1": {
                "attributes": {},
                "parameter_default_values": {},
                "ports": {},
                "cells": {},
                "memories": {},
                "netnames": {},
            }
        },
        "models": {},
    }

    setup_mocks(monkeypatch, json_data, tmp_path)
    fake_path = tmp_path / "test_file.v"
    fake_path.touch()
    fake_path.with_suffix(".json").touch()
    yosys_json = YosysJson(fake_path)
    with pytest.raises(ValueError, match="No top module found"):
        _ = yosys_json.get_top_module()


def test_get_top_module_blackbox_fallback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Test get_top_module falls back to blackbox module when no top module exists."""
    json_data = {
        "creator": "Yosys 0.33",
        "modules": {
            "blackbox_mod": {
                "attributes": {"blackbox": 1},
                "parameter_default_values": {},
                "ports": {},
                "cells": {},
                "memories": {},
                "netnames": {},
            }
        },
        "models": {},
    }

    setup_mocks(monkeypatch, json_data, tmp_path)
    fake_path = tmp_path / "test_file.v"
    fake_path.touch()
    fake_path.with_suffix(".json").touch()
    yosys_json = YosysJson(fake_path)
    module_name, module = yosys_json.get_top_module()

    assert module_name == "blackbox_mod"
    assert "blackbox" in module.attributes


def test_get_top_module_prefers_top_over_blackbox(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Test get_top_module prefers a top module over a blackbox module."""
    json_data = {
        "creator": "Yosys 0.33",
        "modules": {
            "blackbox_mod": {
                "attributes": {"blackbox": 1},
                "parameter_default_values": {},
                "ports": {},
                "cells": {},
                "memories": {},
                "netnames": {},
            },
            "top_mod": {
                "attributes": {"top": 1},
                "parameter_default_values": {},
                "ports": {},
                "cells": {},
                "memories": {},
                "netnames": {},
            },
        },
        "models": {},
    }

    setup_mocks(monkeypatch, json_data, tmp_path)
    fake_path = tmp_path / "test_file.v"
    fake_path.touch()
    fake_path.with_suffix(".json").touch()
    yosys_json = YosysJson(fake_path)
    module_name, module = yosys_json.get_top_module()

    assert module_name == "top_mod"
    assert "top" in module.attributes


def test_get_net_port_src_sinks(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Test get_net_port_src_sinks method."""
    json_data = {
        "creator": "Yosys 0.33",
        "modules": {
            "module1": {
                "attributes": {},
                "parameter_default_values": {},
                "ports": {},
                "cells": {
                    "A": {
                        "hide_name": "",
                        "attributes": {},
                        "parameters": {},
                        "type": "DFF",
                        "port_directions": {"A": "input", "Y": "output"},
                        "connections": {
                            "A": [1],
                            "Y": [2],
                        },
                    },
                    "B": {
                        "hide_name": "",
                        "attributes": {},
                        "parameters": {},
                        "type": "DFF",
                        "port_directions": {"A": "input", "Y": "output"},
                        "connections": {
                            "A": [2],
                            "Y": [3],
                        },
                    },
                },
                "memories": {},
                "netnames": {},
            }
        },
        "models": {},
    }

    setup_mocks(monkeypatch, json_data, tmp_path)
    fake_path = tmp_path / "test_file.v"
    fake_path.touch()
    fake_path.with_suffix(".json").touch()
    yosys_json = YosysJson(fake_path)

    assert yosys_json.get_net_port_src_sinks(2) == (("A", "Y"), [("B", "A")])
