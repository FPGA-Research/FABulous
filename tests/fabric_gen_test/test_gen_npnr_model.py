"""Tests for nextpnr model generation, focusing on bel.v3 timing output."""

from pathlib import Path

import pytest
from pytest_mock import MockerFixture

from fabulous.fabric_cad.gen_npnr_model import (
    PLACEMENT_ESTIMATE_TEXT,
    bel_lines,
    gen_nextpnr_model,
    generate_nextpnr_model,
)
from fabulous.fabric_cad.timing_model.models import (
    BelDelayTiming,
    BelTiming,
    TimingModelTarget,
)
from fabulous.fabric_definition.bel import Bel
from fabulous.fabric_definition.define import IO
from fabulous.fabric_definition.fabric import Fabric
from fabulous.fabric_definition.switch_matrix import SwitchMatrix
from tests.conftest import make_empty_tile, make_fabric_from_grid

NEXTPNR_ARTIFACTS = (
    "pips.txt",
    "bel.txt",
    "bel.v2.txt",
    "bel.v3.txt",
    "template.pcf",
    "placement_estimate.txt",
)


@pytest.fixture
def lut_fabric() -> Fabric:
    """Build one LUT tile without invoking an external HDL parser.

    Returns
    -------
    Fabric
        In-memory fabric containing one LUT tile and one switch-matrix connection.
    """
    bel = Bel(
        src=Path("LUT4c_frame_config_dffesr.v"),
        prefix="LA_",
        module_name="LUT4c_frame_config_dffesr",
        internal=[
            ("LA_I0", IO.INPUT),
            ("LA_I1", IO.INPUT),
            ("LA_I2", IO.INPUT),
            ("LA_I3", IO.INPUT),
            ("LA_Ci", IO.INPUT),
            ("LA_SR", IO.INPUT),
            ("LA_EN", IO.INPUT),
            ("LA_O", IO.OUTPUT),
            ("LA_Co", IO.OUTPUT),
        ],
        external=[],
        config_port=[],
        shared_port=[("UserCLK", IO.INPUT)],
        config_bit=0,
        bel_map={},
        user_clk=True,
        ports_vectors={},
        carry={},
        local_shared={},
    )
    tile = make_empty_tile("LUT4AB", pin_order_config={})
    tile.bels = [bel]
    tile.with_user_clk = True
    tile.switch_matrix = SwitchMatrix(
        matrix_file=Path(), connections={"LA_O": ["J_BEG"]}
    )
    return make_fabric_from_grid([[tile]])


def test_generate_nextpnr_model_emits_the_full_artifact_set(lut_fabric: Fabric) -> None:
    """The nextpnr backend emits its six model files with `gen_nextpnr_model`'s text.

    The CLI writes these out verbatim, so a backend dropping or renaming a file
    breaks downstream nextpnr invocations.
    """
    pips, bel, bel_v2, bel_v3, constraints = gen_nextpnr_model(lut_fabric)

    assert generate_nextpnr_model(lut_fabric) == {
        "pips.txt": pips,
        "bel.txt": bel,
        "bel.v2.txt": bel_v2,
        "bel.v3.txt": bel_v3,
        "template.pcf": constraints,
        "placement_estimate.txt": PLACEMENT_ESTIMATE_TEXT,
    }


TIMING_ARC_KEYWORDS = ("Delay,", "SetupHold,", "ClkToOut,", "Clock,")


@pytest.mark.parametrize("pip_model", [False, True], ids=["untimed", "pips-only"])
def test_bel_v3_has_no_arcs_without_bel_characterization(
    lut_fabric: Fabric, mocker: MockerFixture, pip_model: bool
) -> None:
    """Without BEL characterization, bel.v3 adds only the clock arrival time."""
    fake_model = mocker.Mock()
    fake_model.pip_delay.return_value = 6.0

    _, _, belv2, belv3, _ = gen_nextpnr_model(
        lut_fabric,
        fake_model if pip_model else None,
        target=TimingModelTarget.PIPS,
    )

    assert "BelBegin,X0Y0,A,FABULOUS_LC,LA_" in belv2
    assert "BelBegin,X0Y0,A,FABULOUS_LC,LA_" in belv3
    assert "GlobalClk,1.0" in belv3
    assert "GlobalClk\n" in belv2
    for keyword in TIMING_ARC_KEYWORDS:
        assert keyword not in belv2
        assert keyword not in belv3
    fake_model.bel_timing.assert_not_called()


def make_pin_bel(internal: list[tuple[str, IO]], external: list[tuple[str, IO]]) -> Bel:
    """Build a clocked BEL called `MyPads` with prefix `A_`.

    Parameters
    ----------
    internal : list[tuple[str, IO]]
        Ports connected to the switch matrix, as `(prefixed name, direction)`.
    external : list[tuple[str, IO]]
        `EXTERNAL` ports, as `(prefixed name, direction)`.

    Returns
    -------
    Bel
        The BEL.
    """
    return Bel(
        src=Path("MyPads.v"),
        prefix="A_",
        module_name="MyPads",
        internal=internal,
        external=external,
        config_port=[],
        shared_port=[("UserCLK", IO.INPUT)],
        config_bit=0,
        bel_map={},
        user_clk=True,
        ports_vectors={},
        carry={},
        local_shared={},
    )


@pytest.mark.parametrize(
    ("internal", "external"),
    [
        pytest.param(
            [("A_O0", IO.OUTPUT), ("A_O1", IO.OUTPUT)],
            [("A_I0", IO.INPUT), ("A_I1", IO.INPUT)],
            id="input-pads",
        ),
        pytest.param([("A_I0", IO.INPUT)], [("A_O0", IO.OUTPUT)], id="output-pad"),
        pytest.param(
            [
                ("A_I", IO.INPUT),
                ("A_T", IO.INPUT),
                ("A_O", IO.OUTPUT),
                ("A_Q", IO.OUTPUT),
            ],
            [("A_I_top", IO.OUTPUT), ("A_T_top", IO.OUTPUT), ("A_O_top", IO.INPUT)],
            id="bidirectional-pad",
        ),
    ],
)
def test_io_bel_is_constrained_without_hardcoded_arcs(
    internal: list[tuple[str, IO]],
    external: list[tuple[str, IO]],
) -> None:
    """An I/O BEL of any name gets a `set_io` line and no hardcoded arcs."""
    bel = make_pin_bel(internal, external)

    _, _, v3_lines, constraints = bel_lines(bel, "A", 0, 0)

    assert not [line for line in v3_lines if line.startswith(TIMING_ARC_KEYWORDS)]
    assert constraints == ["set_io Tile_X0Y0_A Tile_X0Y0.A"]


def test_bel_without_external_ports_is_not_constrained(lut_fabric: Fabric) -> None:
    """Only I/O BELs get a `set_io` line."""
    tile = lut_fabric.tile[0][0]
    assert tile is not None

    *_, constraints = bel_lines(tile.bels[0], "A", 0, 0)

    assert constraints == []


def test_placement_estimate_text_has_only_tunables() -> None:
    """placement_estimate.txt leaves per-type estimates to nextpnr's defaults."""
    assert PLACEMENT_ESTIMATE_TEXT.splitlines() == [
        "delayScale=3.0",
        "delayOffset=3.0",
        "delayEpsilon=0.25",
        "ripupPenalty=0.5",
        "carryPredictDelay=0.5",
        "pipDelayScale=0.05",
    ]


@pytest.mark.parametrize(
    ("target", "expect_pips", "expect_bels"),
    [
        pytest.param(TimingModelTarget.PIPS, True, False, id="pips"),
        pytest.param(TimingModelTarget.BELS, False, True, id="bels"),
        pytest.param(TimingModelTarget.BOTH, True, True, id="both"),
    ],
)
def test_gen_nextpnr_model_computes_only_selected_timing(
    lut_fabric: Fabric,
    mocker: MockerFixture,
    target: TimingModelTarget,
    expect_pips: bool,
    expect_bels: bool,
) -> None:
    """The target controls expensive timing calls, not only file selection."""
    fake_model = mocker.Mock()
    fake_model.pip_delay.return_value = 6.0
    fake_model.bel_timing.return_value = BelTiming()

    gen_nextpnr_model(lut_fabric, fake_model, target=target)

    assert bool(fake_model.pip_delay.call_count) is expect_pips
    assert bool(fake_model.bel_timing.call_count) is expect_bels


def test_gen_nextpnr_model_serializes_timing_returned_by_model(
    lut_fabric: Fabric, mocker: MockerFixture
) -> None:
    """BEL values returned by the timing model are written into bel.v3."""
    fake_model = mocker.Mock()
    fake_model.bel_timing.return_value = BelTiming(
        arcs=(BelDelayTiming(source="I0", sink="O", delay=9.75, condition="FF=0"),)
    )

    _, _, _, bel_v3, _ = gen_nextpnr_model(
        lut_fabric, fake_model, target=TimingModelTarget.BELS
    )

    assert "Delay,I0,O,9.75,FF=0" in bel_v3
    fake_model.pip_delay.assert_not_called()


def test_gen_nextpnr_model_dispatches_custom_bels_to_timing_model(
    lut_fabric: Fabric, mocker: MockerFixture
) -> None:
    """Custom BELs are dispatched without requiring a predefined template."""
    custom_bel = Bel(
        src=Path("CustomAccumulator.v"),
        prefix="ACC_",
        module_name="custom_accumulator",
        internal=[("ACC_A", IO.INPUT), ("ACC_Y", IO.OUTPUT)],
        external=[],
        config_port=[],
        shared_port=[],
        config_bit=0,
        bel_map={},
        user_clk=False,
        ports_vectors={},
        carry={},
        local_shared={},
    )
    tile = lut_fabric.tile[0][0]
    assert tile is not None
    tile.bels.append(custom_bel)
    fake_model = mocker.Mock()

    def characterize(_tile_name: str, bel: Bel) -> BelTiming:
        """Return a recognizable characterized arc for the custom BEL.

        Parameters
        ----------
        _tile_name : str
            Tile type receiving the BEL.
        bel : Bel
            BEL definition sent by nextpnr model generation.

        Returns
        -------
        BelTiming
            Empty timing for the LUT or a recognizable custom timing result.
        """
        if bel is custom_bel:
            return BelTiming(arcs=(BelDelayTiming("A", "Y", 4.25),))
        return BelTiming()

    fake_model.bel_timing.side_effect = characterize

    _, _, _, bel_v3, _ = gen_nextpnr_model(
        lut_fabric, fake_model, target=TimingModelTarget.BELS
    )

    assert fake_model.bel_timing.call_count == 2
    assert any(
        call.args[1] is custom_bel for call in fake_model.bel_timing.call_args_list
    )
    assert "BelBegin,X0Y0,B,CustomAccumulator,ACC_" in bel_v3
    assert "Delay,A,Y,4.25" in bel_v3


@pytest.mark.parametrize(
    ("target", "expect_pips", "expect_bels"),
    [
        pytest.param(TimingModelTarget.PIPS, True, False, id="pips"),
        pytest.param(TimingModelTarget.BELS, False, True, id="bels"),
        pytest.param(TimingModelTarget.BOTH, True, True, id="both"),
    ],
)
def test_generate_nextpnr_model_forwards_target(
    lut_fabric: Fabric,
    mocker: MockerFixture,
    target: TimingModelTarget,
    expect_pips: bool,
    expect_bels: bool,
) -> None:
    """The backend entry point characterizes only the timing `target` selects."""
    fake_model = mocker.Mock()
    fake_model.pip_delay.return_value = 6.0
    fake_model.bel_timing.return_value = BelTiming()

    artifacts = generate_nextpnr_model(lut_fabric, fake_model, target)

    assert tuple(artifacts) == NEXTPNR_ARTIFACTS
    assert bool(fake_model.pip_delay.call_count) is expect_pips
    assert bool(fake_model.bel_timing.call_count) is expect_bels


def test_gen_nextpnr_model_emits_a_repeated_constant_input_once(
    lut_fabric: Fabric,
) -> None:
    """A mux padded with repeated `GND0` inputs has one pip per input name."""
    tile = lut_fabric.tile_dic["LUT4AB"]
    tile.switch_matrix = SwitchMatrix(
        matrix_file=Path(), connections={"J_BEG": ["LA_O", "GND0", "GND0", "VCC0"]}
    )
    pips = gen_nextpnr_model(lut_fabric)[0].splitlines()
    assert [p.rsplit(",", 1)[1] for p in pips if not p.startswith("#")] == [
        "LA_O.J_BEG",
        "GND0.J_BEG",
        "VCC0.J_BEG",
    ]
