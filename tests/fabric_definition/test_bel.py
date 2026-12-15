"""Tests for the `BelPort` views of a `Bel`."""

from pathlib import Path

import pytest

from fabulous.fabric_definition.bel import Bel
from fabulous.fabric_definition.define import IO
from fabulous.fabric_generator.parser.parse_hdl import parse_bel_file
from fabulous.fabulous_settings import init_context


def make_bel(
    internal: list[tuple[str, IO]],
    *,
    external: list[tuple[str, IO]] | None = None,
    prefix: str = "LA_",
    user_clk: bool = False,
) -> Bel:
    """Build a LUT-style BEL with the given ports.

    Parameters
    ----------
    internal : list[tuple[str, IO]]
        Internal ports as `(prefixed name, direction)`.
    external : list[tuple[str, IO]] | None
        External ports as `(prefixed name, direction)`. Defaults to none.
    prefix : str
        BEL prefix.
    user_clk : bool
        Whether the BEL has a `UserCLK` port.

    Returns
    -------
    Bel
        The BEL.
    """
    return Bel(
        src=Path("LUT4c_frame_config_dffesr.v"),
        prefix=prefix,
        module_name="LUT4c_frame_config_dffesr",
        internal=internal,
        external=external or [],
        config_port=[],
        shared_port=[("UserCLK", IO.INPUT)] if user_clk else [],
        config_bit=0,
        bel_map={},
        user_clk=user_clk,
        ports_vectors={},
        carry={},
        local_shared={},
    )


@pytest.mark.parametrize("prefix", ["", "LA_"])
def test_bel_ports_follow_the_parsed_ports(prefix: str) -> None:
    bel = make_bel(
        [
            (f"{prefix}I0", IO.INPUT),
            (f"{prefix}O", IO.OUTPUT),
            (f"{prefix}I1", IO.INPUT),
        ],
        external=[(f"{prefix}PAD_I", IO.INPUT), (f"{prefix}PAD_O", IO.OUTPUT)],
        prefix=prefix,
    )

    assert [p.name for p in bel.input_ports] == [f"{prefix}I0", f"{prefix}I1"]
    assert [p.name for p in bel.output_ports] == [f"{prefix}O"]
    assert [p.name for p in bel.external_input_ports] == [f"{prefix}PAD_I"]
    assert [p.name for p in bel.external_output_ports] == [f"{prefix}PAD_O"]
    internal_ports = bel.input_ports + bel.output_ports
    external_ports = bel.external_input_ports + bel.external_output_ports
    assert {p.prefix for p in internal_ports + external_ports} == {prefix}
    assert {p.width for p in internal_ports + external_ports} == {1}
    assert not any(p.external for p in internal_ports)
    assert all(p.external for p in external_ports)
    assert all(p.is_input for p in bel.input_ports + bel.external_input_ports)
    assert all(p.is_output for p in bel.output_ports + bel.external_output_ports)


@pytest.mark.parametrize("user_clk", [True, False])
def test_user_clk_port(user_clk: bool) -> None:
    bel = make_bel([("LA_I0", IO.INPUT)], user_clk=user_clk)

    if user_clk:
        assert bel.user_clk_port is not None
        assert bel.user_clk_port.name == "UserCLK"
        assert bel.user_clk_port.is_clock
    else:
        assert bel.user_clk_port is None


@pytest.mark.parametrize(
    ("internal", "external"),
    [
        pytest.param([("I0", IO.INPUT)], [], id="internal"),
        pytest.param([], [("PAD", IO.INPUT)], id="external"),
    ],
)
def test_port_without_the_bel_prefix_is_rejected(
    internal: list[tuple[str, IO]], external: list[tuple[str, IO]]
) -> None:
    with pytest.raises(ValueError, match="does not start with prefix LA_"):
        make_bel(internal, external=external)


def test_identically_built_bels_are_equal() -> None:
    internal = [("LA_I0", IO.INPUT), ("LA_O", IO.OUTPUT)]

    assert make_bel(internal) == make_bel(internal)


@pytest.mark.parametrize(
    ("internal", "external", "is_io"),
    [
        pytest.param(
            [("LA_O0", IO.OUTPUT)], [("LA_I0", IO.INPUT)], True, id="input-pad"
        ),
        pytest.param(
            [("LA_I0", IO.INPUT)], [("LA_O0", IO.OUTPUT)], True, id="output-pad"
        ),
        pytest.param([], [("LA_C_bit0", IO.OUTPUT)], False, id="external-only"),
        pytest.param(
            [("LA_I0", IO.INPUT), ("LA_O", IO.OUTPUT)], [], False, id="routing-only"
        ),
    ],
)
def test_io_bel_has_external_and_routing_ports(
    internal: list[tuple[str, IO]],
    external: list[tuple[str, IO]],
    is_io: bool,
) -> None:
    """A BEL is an I/O BEL when it links the routing to top-level ports."""
    bel = make_bel(internal, external=external, user_clk=True)

    assert bel.is_io is is_io


@pytest.mark.parametrize(
    ("bel_file", "external_ports", "is_io"),
    [
        pytest.param(
            "W_IO/IO_1_bidirectional_frame_config_pass.v",
            {"I_top", "T_top", "O_top"},
            True,
            id="bidirectional-pad",
        ),
        pytest.param(
            "RAM_IO/InPass4_frame_config_mux.v",
            {"I0", "I1", "I2", "I3"},
            True,
            id="input-pads",
        ),
        pytest.param(
            "W_IO/Config_access.v",
            {"C_bit0", "C_bit1", "C_bit2", "C_bit3"},
            False,
            id="config-access",
        ),
        pytest.param(
            "LUT4AB/LUT4c_frame_config_dffesr.v", set(), False, id="shared-clock"
        ),
    ],
)
def test_parsed_external_attribute_sets_belport_external(
    project: Path, bel_file: str, external_ports: set[str], is_io: bool
) -> None:
    """`(* FABulous, EXTERNAL *)` without `SHARED_PORT` sets `BelPort.external`."""
    init_context(project)
    bel = parse_bel_file(project / "Tile" / bel_file, "A_")
    ports = [
        *bel.input_ports,
        *bel.output_ports,
        *bel.external_input_ports,
        *bel.external_output_ports,
    ]

    assert {p.name.removeprefix("A_") for p in ports if p.external} == external_ports
    assert bel.is_io is is_io
