"""Tests for nextpnr model generation, its timing output and its files."""

from copy import deepcopy
from dataclasses import replace
from pathlib import Path

import pytest
from pytest_mock import MockerFixture

from fabulous.fabric_cad import gen_npnr_model
from fabulous.fabric_cad.gen_nextpnr_model import (
    CLOCK_DELAY,
    DUMMY_PIP_DELAY,
    NextpnrModel,
    emit_nextpnr_model,
    placement_estimate,
    render_arcs,
    set_placeholder_timing,
    write_timing_files,
)
from fabulous.fabric_cad.timing_model.models import TimingModelTarget
from fabulous.fabric_definition.bel import Bel, BelArcs, DelayArc, FeatureIs
from fabulous.fabric_definition.configmem import empty_config_mem
from fabulous.fabric_definition.define import IO, Direction, PnRTool
from fabulous.fabric_definition.fabric import Fabric
from fabulous.fabric_definition.port import BelPort
from fabulous.fabric_definition.supertile import SuperTile
from fabulous.fabric_definition.switch_matrix import SwitchMatrix, SwitchPip
from fabulous.fabric_definition.tile import Tile
from fabulous.fabric_definition.timing import ns
from fabulous.fabric_definition.wire import Wire, WirePip
from fabulous.fabulous_api import FABulous_API
from tests.conftest import make_fabric_from_grid, make_stacked_super_tile_fabric


def tile_at(fabric: Fabric, x: int = 0, y: int = 0) -> Tile:
    """Return the tile at `(x, y)`, which the test fabric must have."""
    tile = fabric.tile[y][x]
    assert tile is not None
    return tile


def with_bel_arcs(fabric: Fabric, arcs: list[BelArcs]) -> Fabric:
    """Set placeholder timing, then `arcs` on the BELs of tile X0Y0 in order."""
    set_placeholder_timing(fabric)
    for bel, bel_arcs in zip(tile_at(fabric).bels, arcs, strict=True):
        bel.arcs = bel_arcs
    return fabric


def test_emit_nextpnr_model_writes_timing_only_in_bel_v3(lut_fabric: Fabric) -> None:
    """The bel.v3 block mirrors bel.v2 and adds the FABULOUS_LC timing arcs."""
    set_placeholder_timing(lut_fabric)
    model = emit_nextpnr_model(lut_fabric)
    belv2, belv3 = model.bel_v2, model.bel_v3

    # The structural definition is shared between v2 and v3.
    assert "BelBegin,X0Y0,A,FABULOUS_LC,LA_" in belv2
    assert "BelBegin,X0Y0,A,FABULOUS_LC,LA_" in belv3

    # v3 carries the LC timing arcs reproducing nextpnr's defaults.
    assert "Delay,I0,O,3.0,FF=0" in belv3
    assert "Delay,Ci,Co,0.2,Ci/Co?" in belv3
    assert "SetupHold,I0,CLK,2.5,0.1,FF=1" in belv3

    # Q is the cell's renamed FF output port (pack.cc renames O -> Q when the
    # FF is used) - a real cell port, so its clock-to-out arc is authored
    # here directly, same as every other BEL-internal constant.
    assert "ClkToOut,Q,CLK,1.0,FF=1" in belv3

    # Clock arrival time is per flop in v3; v2 keeps the bare command.
    assert "GlobalClk,1.0" in belv3
    assert "GlobalClk\n" in belv2
    assert "GlobalClk," not in belv2

    # v2 must not contain any timing lines.
    for keyword in ("Delay,", "SetupHold,", "ClkToOut,", "Clock,"):
        assert keyword not in belv2


def test_placeholder_timing_times_every_copy_of_a_tile_type(
    lut_fabric: Fabric,
) -> None:
    """The tile type, each grid placement and each supertile member are timed."""
    lut = lut_fabric.tile_dic["LUT4AB"]
    fabric = make_fabric_from_grid([[deepcopy(lut), deepcopy(lut)]])
    fabric.tile_dic = {lut.name: lut}
    tile_at(fabric, 1).wire_list = [Wire(Direction.JUMP, "A0", 0, 0, "B0", "", "")]
    member = deepcopy(lut)
    fabric.super_tile_dic = {
        "ST": SuperTile(
            name="ST",
            tile_dir=Path(),
            config_mem=empty_config_mem(Path("ST_ConfigMem.csv")),
            tiles=[member],
            tile_map=[[member]],
        )
    }

    set_placeholder_timing(fabric)

    copies = list(fabric.tile_copies())
    assert len(copies) == 4
    assert len({id(tile.bels[0]) for tile in copies}) == 4
    assert all(tile.bels[0].arcs == copies[0].bels[0].arcs for tile in copies)
    assert copies[0].bels[0].arcs != BelArcs()
    assert all(
        tile.switch_matrix.pip_delays == {SwitchPip(src="J_BEG", dst="LA_O"): ns(8)}
        for tile in copies
    )
    assert [wire.delay for wire in tile_at(fabric, 1).wire_list] == [DUMMY_PIP_DELAY]
    assert fabric.clock_arrival == CLOCK_DELAY


@pytest.mark.parametrize("on_super_tile", [False, True])
def test_emit_rejects_a_bel_without_arcs(
    lut_fabric: Fabric, *, on_super_tile: bool
) -> None:
    """A placed tile or supertile BEL with no arcs is an error, not a default."""
    tile = tile_at(lut_fabric)
    super_bel = deepcopy(tile.bels[0])
    super_bel.prefix = "ST_"
    lut_fabric.super_tile_dic = {
        "ST": SuperTile(
            name="ST",
            tile_dir=Path(),
            config_mem=empty_config_mem(Path("ST_ConfigMem.csv")),
            tiles=[tile],
            tile_map=[[tile]],
            bels=[super_bel],
        )
    }
    set_placeholder_timing(lut_fabric)
    untimed = (lut_fabric.super_tile_dic["ST"] if on_super_tile else tile).bels[0]
    untimed.arcs = None

    with pytest.raises(
        ValueError, match=rf"BEL {untimed.prefix}{untimed.name} has no timing arcs"
    ):
        emit_nextpnr_model(lut_fabric)


@pytest.mark.parametrize(
    ("pip_delays", "error"),
    [(None, "has no pip delays"), ({}, "No delay for")],
    ids=["unset", "missing-pip"],
)
@pytest.mark.parametrize("on_super_tile", [False, True])
def test_emit_rejects_a_switch_pip_without_delay(
    lut_fabric: Fabric, *, on_super_tile: bool, pip_delays: dict | None, error: str
) -> None:
    """A placed tile or supertile switch pip with no delay is an error."""
    tile = tile_at(lut_fabric)
    super_tile = SuperTile(
        name="ST",
        tile_dir=Path(),
        config_mem=empty_config_mem(Path("ST_ConfigMem.csv")),
        tiles=[tile],
        tile_map=[[tile]],
        switch_matrix=SwitchMatrix(matrix_file=Path(), connections={"ST_I0": ["X"]}),
    )
    lut_fabric.super_tile_dic = {"ST": super_tile}
    set_placeholder_timing(lut_fabric)
    if on_super_tile:
        assert super_tile.switch_matrix is not None
        super_tile.switch_matrix = replace(
            super_tile.switch_matrix, pip_delays=pip_delays
        )
    else:
        tile.switch_matrix = replace(tile.switch_matrix, pip_delays=pip_delays)
    with pytest.raises(ValueError, match=error):
        emit_nextpnr_model(lut_fabric)


def test_emit_rejects_a_wire_without_delay(lut_fabric: Fabric) -> None:
    """A placed wire with no delay is an error."""
    tile = tile_at(lut_fabric)
    tile.wire_list = [Wire(Direction.JUMP, "A0", 0, 0, "B0", "", "")]
    set_placeholder_timing(lut_fabric)
    tile.wire_list = [replace(wire, delay=None) for wire in tile.wire_list]

    with pytest.raises(ValueError, match=r"Wire A0-X0Y0>B0 .* has no delay"):
        emit_nextpnr_model(lut_fabric)


def test_emit_rejects_a_clocked_fabric_without_clock_arrival(
    lut_fabric: Fabric,
) -> None:
    """A fabric with a clocked BEL needs a clock arrival."""
    set_placeholder_timing(lut_fabric)
    lut_fabric.clock_arrival = None

    with pytest.raises(ValueError, match="no clock arrival"):
        emit_nextpnr_model(lut_fabric)


def test_bel_that_is_no_logic_cell_or_pin_has_no_placeholder_arcs() -> None:
    """A BEL that is neither a logic cell nor a fabric pin gets no bel.v3 arcs."""
    arcs = BelArcs.placeholder(
        inputs=[BelPort("I", IO.INPUT, 1), BelPort("T", IO.INPUT, 1)],
        outputs=[BelPort("O", IO.OUTPUT, 1), BelPort("Q", IO.OUTPUT, 1)],
    )

    assert render_arcs(arcs, logic_cell=False) == []


def test_placement_estimate_has_tunables_and_the_fabric_cell_types(
    lut_fabric: Fabric,
) -> None:
    """The estimate carries the tunables and one block per timed cell type.

    The tunables reproduce nextpnr's historical defaults. The fabric has only a
    logic cell, so `FABULOUS_LC` is the only block.
    """
    set_placeholder_timing(lut_fabric)

    text = placement_estimate(lut_fabric)

    for tunable in (
        "delayScale=3.0",
        "delayOffset=3.0",
        "delayEpsilon=0.25",
        "ripupPenalty=0.5",
        "carryPredictDelay=0.5",
        "pipDelayScale=0.05",
    ):
        assert f"{tunable}\n" in text
    assert [line for line in text.splitlines() if line.startswith("BelBegin")] == [
        "BelBegin,FABULOUS_LC"
    ]
    assert "Clock,CLK,FF=1" in text
    assert "Delay,I0,O,3.0,FF=0" in text
    assert "Delay,Ci,Co,0.2,Ci/Co?" in text
    assert "SetupHold,I0,CLK,2.5,0.1,FF=1" in text
    assert "ClkToOut,Q,CLK,1.0,FF=1" in text


def test_placement_estimate_skips_cell_types_without_arcs() -> None:
    """BELs with no timing, like MULADD under placeholder timing, get no block."""
    fabric = make_stacked_super_tile_fabric()
    set_placeholder_timing(fabric)

    assert "BelBegin" not in placement_estimate(fabric)


def test_placement_estimate_takes_the_slowest_copy_of_a_cell_type(
    lut_fabric: Fabric,
) -> None:
    """A cell type timed differently in two tiles gets its slower arcs."""
    lut = lut_fabric.tile_dic["LUT4AB"]
    slow = deepcopy(lut)
    slow.name = "LUT4AB_SLOW"
    lut_fabric = make_fabric_from_grid([[lut, slow]])
    set_placeholder_timing(lut_fabric)
    bel = slow.bels[0]
    bel.arcs = BelArcs(
        delays=(
            DelayArc(
                bel.input_ports[0],
                bel.output_ports[0],
                ns(9.5),
                when=(FeatureIs("FF", False),),
            ),
        )
    )

    text = placement_estimate(lut_fabric)

    assert "Delay,I0,O,9.5,FF=0\n" in text
    assert "Delay,I0,O,3.0,FF=0" not in text
    assert "Delay,I1,O,3.0,FF=0\n" in text


def test_emit_serializes_characterized_pip_delays(lut_fabric: Fabric) -> None:
    """Characterised switch and wire delays are written into pips.txt."""
    tile = tile_at(lut_fabric)
    tile.wire_list = [Wire(Direction.JUMP, "A0", 0, 0, "B0", "", "")]
    lut_fabric.set_timing(
        tile_arcs={"LUT4AB": [BelArcs()]},
        tile_pip_delays={
            "LUT4AB": {
                SwitchPip(src="J_BEG", dst="LA_O"): ns(6.0),
                WirePip("A0", "B0"): ns(0.25),
            }
        },
        super_tile_arcs={},
        super_tile_pip_delays={},
        clock_arrival=CLOCK_DELAY,
    )

    pips = emit_nextpnr_model(lut_fabric).pips

    assert pips.splitlines() == [
        "#Tile-internal pips on tile X0Y0:",
        "X0Y0,J_BEG,X0Y0,LA_O,6.0,J_BEG.LA_O",
        "#Tile-external pips on tile X0Y0:",
        "X0Y0,A0,X0Y0,B0,0.25,A0.B0",
    ]


def test_characterized_bel_timing_replaces_hardcoded_bel_output(
    lut_fabric: Fabric,
) -> None:
    """Characterised BEL timing replaces rather than seeds hardcoded BEL timing."""
    set_placeholder_timing(lut_fabric)
    hardcoded_bel_v3 = emit_nextpnr_model(lut_fabric).bel_v3

    characterized_bel_v3 = emit_nextpnr_model(
        with_bel_arcs(lut_fabric, [BelArcs()])
    ).bel_v3

    assert "Delay,I0,O,3.0,FF=0" in hardcoded_bel_v3
    assert "Delay,I0,O,3.0,FF=0" not in characterized_bel_v3


def test_emit_serializes_characterized_bel_timing(lut_fabric: Fabric) -> None:
    """Characterised BEL values are written into bel.v3."""
    bel = tile_at(lut_fabric).bels[0]
    arcs = BelArcs(
        delays=(
            DelayArc(
                bel.input_ports[0],
                bel.output_ports[0],
                ns(9.75),
                when=(FeatureIs("FF", False),),
            ),
        )
    )

    bel_v3 = emit_nextpnr_model(with_bel_arcs(lut_fabric, [arcs])).bel_v3

    assert "Delay,I0,O,9.75,FF=0" in bel_v3


def test_emit_serializes_custom_bel_timing(lut_fabric: Fabric) -> None:
    """Custom BELs are timed without requiring a predefined template."""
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
    tile_at(lut_fabric).bels.append(custom_bel)
    with_bel_arcs(
        lut_fabric,
        [
            BelArcs(),
            BelArcs(
                delays=(
                    DelayArc(
                        custom_bel.input_ports[0], custom_bel.output_ports[0], ns(4.25)
                    ),
                )
            ),
        ],
    )

    bel_v3 = emit_nextpnr_model(lut_fabric).bel_v3

    assert "BelBegin,X0Y0,B,CustomAccumulator,ACC_" in bel_v3
    assert "Delay,A,Y,4.25" in bel_v3


PLACEHOLDER_PIPS = """\
#Tile-internal pips on tile X0Y0:
X0Y0,J_BEG,X0Y0,LA_O,8,J_BEG.LA_O
#Tile-external pips on tile X0Y0:"""

PLACEHOLDER_BEL_V2 = """\
# BEL descriptions: top left corner Tile_X0Y0, bottom right Tile_X1Y1
#Tile_X0Y0
BelBegin,X0Y0,A,FABULOUS_LC,LA_
I,I0,X0Y0.LA_I0
I,I1,X0Y0.LA_I1
I,I2,X0Y0.LA_I2
I,I3,X0Y0.LA_I3
I,Ci,X0Y0.LA_Ci
I,SR,X0Y0.LA_SR
I,EN,X0Y0.LA_EN
O,O,X0Y0.LA_O
O,Co,X0Y0.LA_Co
GlobalClk
BelEnd"""

PLACEHOLDER_BEL_V3 = """\
# BEL descriptions: top left corner Tile_X0Y0, bottom right Tile_X1Y1
#Tile_X0Y0
BelBegin,X0Y0,A,FABULOUS_LC,LA_
I,I0,X0Y0.LA_I0
I,I1,X0Y0.LA_I1
I,I2,X0Y0.LA_I2
I,I3,X0Y0.LA_I3
I,Ci,X0Y0.LA_Ci
I,SR,X0Y0.LA_SR
I,EN,X0Y0.LA_EN
O,O,X0Y0.LA_O
O,Co,X0Y0.LA_Co
Clock,CLK,FF=1
Delay,I0,O,3.0,FF=0
Delay,I1,O,3.0,FF=0
Delay,I2,O,3.0,FF=0
Delay,I3,O,3.0,FF=0
Delay,Ci,O,3.0,FF=0&I0MUX=1
Delay,Ci,Co,0.2,Ci/Co?
Delay,I1,Co,1.0,Ci/Co?
Delay,I2,Co,1.0,Ci/Co?
SetupHold,I0,CLK,2.5,0.1,FF=1
SetupHold,I1,CLK,2.5,0.1,FF=1
SetupHold,I2,CLK,2.5,0.1,FF=1
SetupHold,I3,CLK,2.5,0.1,FF=1
SetupHold,Ci,CLK,2.5,0.1,FF=1&I0MUX=1
ClkToOut,Q,CLK,1.0,FF=1
GlobalClk,1.0
BelEnd"""


def test_placeholder_model_text(lut_fabric: Fabric) -> None:
    """The placeholder files are pinned byte for byte, with no final newline."""
    set_placeholder_timing(lut_fabric)

    model = emit_nextpnr_model(lut_fabric)

    assert model.pips == PLACEHOLDER_PIPS
    assert model.bel_v2 == PLACEHOLDER_BEL_V2
    assert model.bel_v3 == PLACEHOLDER_BEL_V3
    # The LUT tile has no pinned IO BEL.
    assert model.pcf == ""


MODEL = NextpnrModel(
    pips="pips",
    bel_v2="bel v2",
    bel_v3="bel v3",
    pcf="pcf",
    placement_estimate="placement estimate",
)


def read_files(directory: Path) -> dict[str, str]:
    """Return the text of every file of `directory` by file name."""
    return {path.name: path.read_text() for path in directory.iterdir()}


def test_files_names_each_text_as_nextpnr_reads_it() -> None:
    """All five files are returned, each under the name nextpnr reads it by."""
    assert MODEL.files() == {
        "pips.txt": "pips",
        "bel.v2.txt": "bel v2",
        "bel.v3.txt": "bel v3",
        "template.pcf": "pcf",
        "placement_estimate.txt": "placement estimate",
    }


def test_write_timing_files_rejects_one_path_for_both_files(out: Path) -> None:
    """One destination for both files would lose the pip delays."""
    path = out / "timing.txt"
    path.write_text("previous")

    with pytest.raises(ValueError, match="output paths must be different"):
        write_timing_files(MODEL, pip_file=path, bel_file=path)

    assert read_files(out) == {"timing.txt": "previous"}


@pytest.mark.parametrize(
    ("existing", "expected"),
    [
        pytest.param({}, {}, id="nothing-to-back-up"),
        pytest.param(
            {"pips.txt": "old pips"}, {"pips.backup.txt": "old pips"}, id="pips"
        ),
        pytest.param(
            {"bel.v3.txt": "old bels", "pips.backup.txt": "older pips"},
            {"bel.v3.backup.txt": "old bels", "pips.backup.txt": "older pips"},
            id="bels",
        ),
        pytest.param(
            {"pips.txt": "old pips", "pips.backup.txt": "older pips"},
            {"pips.backup.txt": "old pips"},
            id="backup-replaced",
        ),
    ],
)
def test_write_timing_files_backs_up_existing_files(
    out: Path, existing: dict[str, str], expected: dict[str, str]
) -> None:
    """An existing destination is kept as `<name>.backup.txt` beside the new file."""
    for name, text in existing.items():
        (out / name).write_text(text)

    write_timing_files(MODEL, pip_file=out / "pips.txt", bel_file=out / "bel.v3.txt")

    assert read_files(out) == {
        "pips.txt": "pips",
        "bel.v3.txt": "bel v3",
        **expected,
    }


def test_gen_routing_model_sets_placeholders_on_an_untimed_fabric(
    api: FABulous_API,
) -> None:
    """A fabric that was never characterised gets the placeholder timing."""
    assert not api.fabric.has_timing

    files = api.gen_routing_model(tool=PnRTool.NEXTPNR)

    assert api.fabric.has_timing
    assert files["pips.txt"] == PLACEHOLDER_PIPS
    assert files["bel.v3.txt"] == PLACEHOLDER_BEL_V3


def test_gen_routing_model_keeps_characterised_timing(api: FABulous_API) -> None:
    """Timing already on the fabric is emitted, not reset to the placeholders."""
    bel = api.fabric.tile_dic["LUT4AB"].bels[0]
    api.fabric.set_timing(
        tile_arcs={
            "LUT4AB": [
                BelArcs(
                    delays=(
                        DelayArc(bel.input_ports[0], bel.output_ports[0], ns(9.75)),
                    )
                )
            ]
        },
        tile_pip_delays={"LUT4AB": {SwitchPip(src="J_BEG", dst="LA_O"): ns(6.5)}},
        super_tile_arcs={},
        super_tile_pip_delays={},
        clock_arrival=ns(0.75),
    )

    files = api.gen_routing_model(tool=PnRTool.NEXTPNR)
    pips, bel_v3 = files["pips.txt"], files["bel.v3.txt"]
    assert isinstance(pips, str)
    assert isinstance(bel_v3, str)

    assert "X0Y0,J_BEG,X0Y0,LA_O,6.5,J_BEG.LA_O" in pips
    assert "Delay,I0,O,9.75\n" in bel_v3
    assert "GlobalClk,0.75\n" in bel_v3
    assert "Delay,I0,O,3.0" not in bel_v3
    assert f",{DUMMY_PIP_DELAY}," not in pips


def test_gen_routing_model_characterises_through_the_legacy_generator(
    api: FABulous_API, mocker: MockerFixture
) -> None:
    """A delay model still goes to the legacy generator, which characterises."""
    legacy = mocker.patch.object(
        gen_npnr_model, "generate_nextpnr_model", return_value={"pips.txt": "timed"}
    )
    delay_model = mocker.Mock()

    files = api.gen_routing_model(
        tool=PnRTool.NEXTPNR, delay_model=delay_model, target=TimingModelTarget.PIPS
    )

    assert files == {"pips.txt": "timed"}
    legacy.assert_called_once_with(api.fabric, delay_model, TimingModelTarget.PIPS)
    assert not api.fabric.has_timing


def test_stacked_supertiles_get_the_bitstream_letters() -> None:
    """Supertiles on one master tile take the Z letters the bitstream uses."""
    fabric = make_stacked_super_tile_fabric()
    set_placeholder_timing(fabric)

    bel_v2 = emit_nextpnr_model(fabric).bel_v2

    begins = [line for line in bel_v2.splitlines() if line.startswith("BelBegin,X0Y0")]
    assert begins == [
        "BelBegin,X0Y0,A,MULADD,LA_",
        "BelBegin,X0Y0,B,MULADD,LB_",
        "BelBegin,X0Y0,C,MULADD,SA_",
        "BelBegin,X0Y0,D,MULADD,SB0_",
        "BelBegin,X0Y0,E,MULADD,SB1_",
    ]
