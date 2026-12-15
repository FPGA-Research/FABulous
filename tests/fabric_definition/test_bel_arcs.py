"""Tests for the timing arcs of a BEL."""

from copy import deepcopy
from pathlib import Path

import pytest

from fabulous.fabric_definition.bel import (
    CARRY_CICO_DELAY,
    FF_CLK_TO_Q,
    IO_CLK_TO_OUT,
    IO_HOLD,
    IO_SETUP,
    LUT_DELAY,
    AnyConnected,
    Bel,
    BelArcs,
    ClockArc,
    DelayArc,
    FeatureIs,
    SetupHoldArc,
)
from fabulous.fabric_definition.define import IO
from fabulous.fabric_definition.port import BelPort
from fabulous.fabric_definition.timing import ns
from tests.conftest import make_muladd_bel


def make_bel(
    internal: list[tuple[str, IO]],
    *,
    external: list[tuple[str, IO]] | None = None,
    name: str = "MULADD",
) -> Bel:
    """Return a BEL type `name` with the prefix `LA_` and the given ports."""
    return Bel(
        src=Path(f"{name}.v"),
        prefix="LA_",
        module_name=name,
        internal=internal,
        external=external or [],
        config_port=[],
        shared_port=[],
        config_bit=0,
        bel_map={},
        user_clk=False,
        ports_vectors={},
        carry={},
        local_shared={},
    )


def test_bel_equality_ignores_arcs() -> None:
    """Two BELs that differ only in their timing compare equal."""
    untimed = make_muladd_bel([("SUPER_A", IO.INPUT), ("SUPER_Y", IO.OUTPUT)])
    timed = deepcopy(untimed)
    timed.arcs = BelArcs(
        delays=(DelayArc(timed.input_ports[0], timed.output_ports[0], ns(1.5)),)
    )

    assert untimed == timed


def test_get_arcs_rejects_a_bel_without_timing() -> None:
    """A BEL whose timing was never set is an error, not empty arcs."""
    bel = make_muladd_bel([("SUPER_A", IO.INPUT)])

    with pytest.raises(ValueError, match="BEL SUPER_MULADD has no timing arcs"):
        bel.get_arcs()

    bel.arcs = BelArcs()
    assert bel.get_arcs() == BelArcs()


def test_bel_arcs_reject_clocks_with_one_pin_name() -> None:
    """Two clock ports that a user design would connect by one name are an error."""
    user_clk = BelPort("UserCLK", IO.INPUT, 1, is_clock=True)
    clk = BelPort("CLK", IO.INPUT, 1, prefix="LA_", is_clock=True)

    with pytest.raises(ValueError, match="share a pin name"):
        BelArcs(clocks=(ClockArc(user_clk), ClockArc(clk)))


@pytest.mark.parametrize(
    ("name", "cell_type"),
    [("LUT4c_frame_config_dffesr", "FABULOUS_LC"), ("MULADD", "MULADD")],
)
def test_cell_type_of_a_logic_cell_is_the_nextpnr_cell(
    name: str, cell_type: str
) -> None:
    """Every logic cell is packed as `FABULOUS_LC`; other BELs keep their name."""
    assert make_bel([], name=name).cell_type == cell_type


def test_bel_without_external_ports_has_no_placeholder_arcs() -> None:
    """A BEL nextpnr never timed gets no placeholder arcs."""
    bel = make_bel([("LA_I0", IO.INPUT), ("LA_O0", IO.OUTPUT)])

    assert bel.placeholder_arcs() == BelArcs()


def test_fabric_output_checks_its_numbered_inputs() -> None:
    """A pin with external outputs registers its `I<n>` inputs; others are untimed."""
    bel = make_bel(
        [("LA_I0", IO.INPUT), ("LA_I1", IO.INPUT), ("LA_EN", IO.INPUT)],
        external=[("LA_PAD", IO.OUTPUT)],
    )
    i0, i1, _ = bel.input_ports

    arcs = bel.placeholder_arcs()

    assert [(arc.data, arc.setup, arc.hold) for arc in arcs.checks] == [
        (i0, IO_SETUP, IO_HOLD),
        (i1, IO_SETUP, IO_HOLD),
    ]
    assert {arc.clock.pin_name for arc in arcs.checks} == {"CLK"}
    assert (arcs.clocks, arcs.delays, arcs.clock_to_outs) == ((), (), ())


def test_fabric_input_drives_its_numbered_outputs_from_the_clock() -> None:
    """A pin with external inputs registers its `O<n>` outputs."""
    bel = make_bel(
        [("LA_O0", IO.OUTPUT), ("LA_Q", IO.OUTPUT)], external=[("LA_PAD", IO.INPUT)]
    )

    arcs = bel.placeholder_arcs()

    assert [(arc.out, arc.clock.pin_name, arc.delay) for arc in arcs.clock_to_outs] == [
        (bel.output_ports[0], "CLK", IO_CLK_TO_OUT)
    ]
    assert (arcs.clocks, arcs.delays, arcs.checks) == ((), (), ())


def test_pin_in_both_directions_gets_both_pass_through_arcs() -> None:
    """A pin with external inputs and outputs is timed both ways."""
    bel = make_bel(
        [("LA_I0", IO.INPUT), ("LA_O0", IO.OUTPUT)],
        external=[("LA_PAD_O", IO.OUTPUT), ("LA_PAD_I", IO.INPUT)],
    )

    arcs = bel.placeholder_arcs()

    assert [arc.data for arc in arcs.checks] == bel.input_ports
    assert [arc.out for arc in arcs.clock_to_outs] == bel.output_ports


def test_logic_cell_times_its_own_ports_and_free_ones_it_lacks() -> None:
    """A logic cell uses its own port where it has one by that pin name.

    nextpnr times the pins of `FABULOUS_LC`, so a pin the BEL lacks (here the
    carry output `Co`) still gets an arc, on a port of no BEL.
    """
    bel = make_bel(
        [("LA_I0", IO.INPUT), ("LA_Ci", IO.INPUT), ("LA_O", IO.OUTPUT)],
        name="LUT4c_frame_config_dffesr",
    )
    i0, ci = bel.input_ports
    (out,) = bel.output_ports

    arcs = bel.placeholder_arcs()

    delays = {(arc.src, arc.dst.pin_name): arc for arc in arcs.delays}
    assert delays[i0, "O"] == DelayArc(
        i0, out, LUT_DELAY, when=(FeatureIs("FF", False),)
    )
    carry = delays[ci, "Co"]
    assert carry.dst.prefix == ""
    assert carry.delay == CARRY_CICO_DELAY
    assert carry.when == AnyConnected((ci, carry.dst))
    (clock_to_out,) = arcs.clock_to_outs
    assert (clock_to_out.out, clock_to_out.clock.pin_name, clock_to_out.delay) == (
        out,
        "CLK",
        FF_CLK_TO_Q,
    )


def test_worst_case_keeps_every_arc_at_its_slowest() -> None:
    """Arcs match by pin name across BELs; each keeps its largest delay."""
    fast = make_bel([("LA_I0", IO.INPUT), ("LA_O", IO.OUTPUT)])
    slow = make_bel([("LA_I0", IO.INPUT), ("LA_O", IO.OUTPUT)])
    clk = BelPort.free("UserCLK", IO.INPUT)

    def arcs(bel: Bel, delay: float, setup: float, hold: float) -> BelArcs:
        (i0,), (out,) = bel.input_ports, bel.output_ports
        return BelArcs(
            delays=(DelayArc(i0, out, ns(delay)),),
            checks=(SetupHoldArc(i0, clk, ns(setup), ns(hold)),),
        )

    worst = BelArcs.worst_case([arcs(fast, 1.0, 0.5, 0.25), arcs(slow, 2.0, 0.25, 0.5)])

    assert [arc.delay for arc in worst.delays] == [ns(2.0)]
    assert worst.delays[0].src is fast.input_ports[0]
    assert [(arc.setup, arc.hold) for arc in worst.checks] == [(ns(0.5), ns(0.5))]
