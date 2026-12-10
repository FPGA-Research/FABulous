"""Tests for the CLOCKED_MUX wiring of generated GEN_IO BELs."""

import re
from pathlib import Path

import pytest
from pytest_mock import MockerFixture

from fabulous.fabric_definition.define import IO, MultiplexerStyle
from fabulous.fabric_definition.gen_io import Gen_IO
from fabulous.fabric_generator.gen_fabric import fabric_automation

GEN_IOS = [
    Gen_IO("P", 1, IO.OUTPUT, config_bit=1, clocked_mux=True),
    Gen_IO("R", 2, IO.OUTPUT, config_bit=2, clocked_mux=True),
    Gen_IO("A", 1, IO.INPUT),
    Gen_IO("N", 1, IO.OUTPUT, config_bit=1, clocked_mux=True, inverted=True),
    Gen_IO("M", 1, IO.INPUT, config_bit=1, clocked_mux=True, inverted=True),
]

# Patterns for the selector of each multiplexer, giving (sink, config bit).
SELECT_PATTERNS = {
    (MultiplexerStyle.CUSTOM, ".v"): (
        r"cus_mux21 inst_cus_mux21_\w+ \(.*?\.S\(ConfigBits\[(?P<bit>\d+)\]\),"
        r"\s*\.X\((?P<sink>\w+)\)"
    ),
    (MultiplexerStyle.CUSTOM, ".vhdl"): (
        r"inst_cus_mux21_\w+ : cus_mux21.*?S => ConfigBits\((?P<bit>\d+)\),"
        r"\s*X => (?P<sink>\w+)"
    ),
    (MultiplexerStyle.GENERIC, ".v"): (
        r"assign (?P<sink>\w+) = ConfigBits\[(?P<bit>\d+)\] \?"
    ),
    (MultiplexerStyle.GENERIC, ".vhdl"): (
        r"(?P<sink>\w+) <= (not )?\w+ when \(ConfigBits\((?P<bit>\d+)\) = '0'\)"
    ),
}

# Patterns for the bypass input and the register of each multiplexer.
BYPASS_PATTERNS = {
    (MultiplexerStyle.CUSTOM, ".v"): (
        r"\.A0\((?P<bypass>[^)]+)\),\s*\.A1\((?P<reg>\w+)\)"
    ),
    (MultiplexerStyle.CUSTOM, ".vhdl"): (
        r"A0 => (?P<bypass>[^,]+),\s*A1 => (?P<reg>\w+)"
    ),
    (MultiplexerStyle.GENERIC, ".v"): (
        r"= ConfigBits\[\d+\] \? (?P<reg>\w+) : (?P<bypass>[^;]+);"
    ),
    (MultiplexerStyle.GENERIC, ".vhdl"): (
        r"<= (?P<bypass>[^<]+?) when \(ConfigBits\(\d+\) = '0'\) else (?P<reg>\w+)"
    ),
}

# Pattern for the value a multiplexer's register samples, in both languages.
REGISTER_PATTERN = r"^\s*(?P<reg>\w+_Q\d*) <= (?P<source>[^;]+);$"

# Pattern for a plain assignment from another signal.
DIRECT_PATTERNS = {
    ".v": r"^assign (?P<sink>\w+) = (?P<source>\w+);$",
    ".vhdl": r"^(?P<sink>\w+) <= (?P<source>\w+) after 0 ps;$",
}


@pytest.fixture
def gen_io_text(
    tmp_path: Path, mocker: MockerFixture, request: pytest.FixtureRequest
) -> str:
    """Generate the GEN_IO BEL and return its HDL text."""
    style, suffix = request.param
    # Only the generated text is checked, so skip reading it back with Yosys.
    mocker.patch.object(fabric_automation, "parse_bel_file")
    mocker.patch.object(fabric_automation, "add_bels_to_prim")
    context = mocker.patch.object(fabric_automation, "get_context").return_value
    context.proj_dir = tmp_path
    (tmp_path / "user_design").mkdir()
    bel_path = tmp_path / f"GenIO{suffix}"
    fabric_automation.gen_io_bel(GEN_IOS, bel_path, multiplexer_style=style)
    return bel_path.read_text()


CASES = [
    pytest.param(key, id=f"{key[0].name.lower()}{key[1]}") for key in SELECT_PATTERNS
]


@pytest.mark.parametrize("gen_io_text", CASES, indirect=True)
def test_clocked_mux_is_the_only_driver(
    gen_io_text: str, request: pytest.FixtureRequest
) -> None:
    """A CLOCKED_MUX output is driven by its multiplexer only."""
    suffix = request.node.callspec.params["gen_io_text"][1]
    direct = {
        m["sink"]: m["source"]
        for m in re.finditer(DIRECT_PATTERNS[suffix], gen_io_text, re.MULTILINE)
    }
    assert "P" not in direct
    assert "R0" not in direct
    assert "R1" not in direct
    # A plain GEN_IO keeps its direct assignment.
    assert direct["A_top"] == "A"


@pytest.mark.parametrize("gen_io_text", CASES, indirect=True)
def test_clocked_mux_uses_its_own_config_bit(
    gen_io_text: str, request: pytest.FixtureRequest
) -> None:
    """Each CLOCKED_MUX pin is selected by its own config bit, in order."""
    key = request.node.callspec.params["gen_io_text"]
    selects = {
        m["sink"]: int(m["bit"])
        for m in re.finditer(SELECT_PATTERNS[key], gen_io_text, re.DOTALL)
    }
    assert selects == {"P": 0, "R0": 1, "R1": 2, "N": 3, "M_top": 4}


@pytest.mark.parametrize("gen_io_text", CASES, indirect=True)
def test_clocked_mux_bypass_matches_register(
    gen_io_text: str, request: pytest.FixtureRequest
) -> None:
    """The bypass carries the value the register samples, inversion included."""
    key = request.node.callspec.params["gen_io_text"]
    registers = {
        m["reg"]: m["source"]
        for m in re.finditer(REGISTER_PATTERN, gen_io_text, re.MULTILINE)
    }
    bypasses = {
        m["reg"]: m["bypass"]
        for m in re.finditer(BYPASS_PATTERNS[key], gen_io_text, re.DOTALL)
    }
    assert set(bypasses) == {"P_Q", "R_Q0", "R_Q1", "N_Q", "M_Q"}
    assert bypasses == {reg: registers[reg] for reg in bypasses}
    inv = "not " if key[1] == ".vhdl" else "~"
    assert bypasses["N_Q"] == f"{inv}N_top"
    assert bypasses["M_Q"] == f"{inv}M"
