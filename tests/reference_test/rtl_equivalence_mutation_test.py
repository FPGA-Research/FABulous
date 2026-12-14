"""Mutation tests of the reference RTL equivalence checker.

Each case edits a copy of a 2.2.0 reference project. The checker must report every
functional fault and accept every edit that preserves behaviour.
"""

import os
import shutil
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import pytest

from fabulous.fabric_definition.define import HDLType
from fabulous.fabulous_settings import init_context
from tests.equivalence import EquivalenceFailure, parse_project_cached
from tests.reference_test.reference_projects_test import (
    load_reference_projects_config,
)
from tests.reference_test.rtl_equivalence_test import check_rtl_equivalence

pytestmark = pytest.mark.slow

REFERENCE_PROJECT_NAMES = {
    HDLType.VERILOG: "diff_2.2.0_verilog_reference_demo",
    HDLType.VHDL: "diff_2.2.0_vhdl_reference_demo",
}
MODELS_PACKS = {
    HDLType.VERILOG: Path("Fabric/models_pack.v"),
    HDLType.VHDL: Path("Fabric/models_pack.vhdl"),
}
SWITCH_MATRIX = "Tile/LUT4AB/LUT4AB_switch_matrix.v"
CONFIG_MEM = "Tile/LUT4AB/LUT4AB_ConfigMem.v"
BEL = "Tile/LUT4AB/LUT4c_frame_config_dffesr.v"
TILE = "Tile/LUT4AB/LUT4AB.v"
FABRIC = "Fabric/eFPGA.v"
MODELS_PACK = "Fabric/models_pack.v"
BLOCK_RAM = "Fabric/BlockRAM_1KB.v"
VHDL_SWITCH_MATRIX = "Tile/LUT4AB/LUT4AB_switch_matrix.vhdl"
VHDL_CONFIG_MEM = "Tile/LUT4AB/LUT4AB_ConfigMem.vhdl"
VHDL_BEL = "Tile/LUT4AB/LUT4c_frame_config_dffesr.vhdl"

MUX_PORTS = """    .A0(N1BEG0_input[0]),
    .A1(N1BEG0_input[1]),
    .A2(N1BEG0_input[2]),
    .A3(N1BEG0_input[3]),
    .S0(ConfigBits[0+0]),
    .S0N(ConfigBits_N[0+0]),
    .S1(ConfigBits[0+1]),
    .S1N(ConfigBits_N[0+1]),
    .X(N1BEG0)
"""
MUX_PORTS_REVERSED = (
    ",\n".join(reversed(MUX_PORTS.replace(",", "").splitlines())) + "\n"
)
MUX_INSTANCE = f"cus_mux41 inst_cus_mux41_N1BEG0 (\n{MUX_PORTS});"
MUX_AS_LOGIC = (
    "assign N1BEG0 = ConfigBits[0+1]"
    " ? (ConfigBits[0+0] ? N1BEG0_input[3] : N1BEG0_input[2])"
    " : (ConfigBits[0+0] ? N1BEG0_input[1] : N1BEG0_input[0]);"
)
LATCH_BIT24 = """config_latch Inst_Frame0_bit24 (
    .D(FrameData[24]),
    .E(FrameStrobe[0]),
    .Q(ConfigBits[242]),
    .QN(ConfigBits_N[242])
);
"""
LATCH_BIT23 = """config_latch Inst_Frame0_bit23 (
    .D(FrameData[23]),
    .E(FrameStrobe[0]),
    .Q(ConfigBits[243]),
    .QN(ConfigBits_N[243])
);
"""
FLOP = """    always @(posedge UserCLK) begin
        if (EN) begin
            if (SR) LUT_flop <= c_reset_value;
            else LUT_flop <= LUT_out;
        end
    end
"""


@dataclass(frozen=True)
class Edit:
    """Replace `old` with `new` in `file`, once unless `replace_all` is set."""

    file: str
    old: str
    new: str
    replace_all: bool = False


@dataclass(frozen=True)
class Mutation:
    """Edits to the `language` reference project and whether they change behaviour."""

    name: str
    language: HDLType
    functional: bool
    edits: tuple[Edit, ...]


def swap(file: str, first: str, second: str) -> tuple[Edit, ...]:
    """Return edits that exchange the unique strings `first` and `second`."""
    placeholder = "@@swap@@"
    return (
        Edit(file=file, old=first, new=placeholder),
        Edit(file=file, old=second, new=first),
        Edit(file=file, old=placeholder, new=second),
    )


MUTATIONS = [
    Mutation(
        name="mux_input_order",
        language=HDLType.VERILOG,
        functional=True,
        edits=(
            Edit(
                file=SWITCH_MATRIX,
                old="{J_l_CD_END1,JW2END3,",
                new="{JW2END3,J_l_CD_END1,",
            ),
        ),
    ),
    Mutation(
        name="mux_select_bits_swapped",
        language=HDLType.VERILOG,
        functional=True,
        edits=(
            Edit(
                file=SWITCH_MATRIX,
                old=".S0(ConfigBits[0+0]),",
                new=".S0(ConfigBits[0+1]),",
            ),
            Edit(
                file=SWITCH_MATRIX,
                old=".S1(ConfigBits[0+1]),",
                new=".S1(ConfigBits[0+0]),",
            ),
        ),
    ),
    Mutation(
        name="output_tied_low",
        language=HDLType.VERILOG,
        functional=True,
        edits=(
            Edit(
                file=SWITCH_MATRIX,
                old="assign N2BEG0 = JN2END0;",
                new="assign N2BEG0 = 1'b0;",
            ),
        ),
    ),
    Mutation(
        name="latch_bits_swapped",
        language=HDLType.VERILOG,
        functional=True,
        edits=swap(CONFIG_MEM, ".Q(ConfigBits[242]),", ".Q(ConfigBits[243]),"),
    ),
    Mutation(
        name="latch_wrong_frame_strobe",
        language=HDLType.VERILOG,
        functional=True,
        edits=(
            Edit(
                file=CONFIG_MEM,
                old=".D(FrameData[24]),\n    .E(FrameStrobe[0]),",
                new=".D(FrameData[24]),\n    .E(FrameStrobe[1]),",
            ),
        ),
    ),
    Mutation(
        name="bel_wrong_reset_bit",
        language=HDLType.VERILOG,
        functional=True,
        edits=(
            Edit(
                file=BEL,
                old="assign c_reset_value = ConfigBits[18];",
                new="assign c_reset_value = ConfigBits[17];",
            ),
        ),
    ),
    Mutation(
        name="bel_clock_edge",
        language=HDLType.VERILOG,
        functional=True,
        edits=(
            Edit(
                file=BEL,
                old="always @(posedge UserCLK)",
                new="always @(negedge UserCLK)",
            ),
        ),
    ),
    Mutation(
        name="bel_reset_over_enable",
        language=HDLType.VERILOG,
        functional=True,
        edits=(
            Edit(
                file=BEL,
                old=FLOP,
                new="""    always @(posedge UserCLK) begin
        if (SR) LUT_flop <= c_reset_value;
        else if (EN) LUT_flop <= LUT_out;
    end
""",
            ),
        ),
    ),
    Mutation(
        name="child_wiring_inverted",
        language=HDLType.VERILOG,
        functional=True,
        edits=(
            Edit(
                file=FABRIC,
                old="Tile_X1Y1_LUT4AB\n    (\n    .N1END(Tile_X1Y2_N1BEG),",
                new="Tile_X1Y1_LUT4AB\n    (\n    .N1END(~Tile_X1Y2_N1BEG),",
            ),
        ),
    ),
    Mutation(
        name="child_type_renamed",
        language=HDLType.VERILOG,
        functional=True,
        edits=(
            Edit(
                file=BEL,
                old="module LUT4c_frame_config_dffesr ",
                new="module LUT4c_dffesr ",
            ),
            Edit(
                file=TILE,
                old="LUT4c_frame_config_dffesr Inst_",
                new="LUT4c_dffesr Inst_",
                replace_all=True,
            ),
        ),
    ),
    Mutation(
        name="child_parameter_overridden",
        language=HDLType.VERILOG,
        functional=True,
        edits=(
            Edit(
                file=TILE,
                old="LUT4AB_switch_matrix Inst_LUT4AB_switch_matrix (",
                new="LUT4AB_switch_matrix #(.NoConfigBits(461)) "
                "Inst_LUT4AB_switch_matrix (",
            ),
        ),
    ),
    Mutation(
        name="models_pack_mux_behaviour",
        language=HDLType.VERILOG,
        functional=True,
        edits=(
            Edit(
                file=MODELS_PACK,
                old="wire B1 = S0 ? A3 : A2;",
                new="wire B1 = S0 ? A2 : A3;",
            ),
        ),
    ),
    Mutation(
        name="blackbox_port_width",
        language=HDLType.VERILOG,
        functional=True,
        edits=(
            Edit(
                file=BLOCK_RAM,
                old="input  wire                  csb0  ,",
                new="input  wire [1:0]            csb0  ,",
            ),
        ),
    ),
    Mutation(
        name="comments_and_whitespace",
        language=HDLType.VERILOG,
        functional=False,
        edits=(
            Edit(
                file=SWITCH_MATRIX,
                old="assign N2BEG0 = JN2END0;",
                new="// pass\n\n   assign    N2BEG0   =\n  JN2END0 ;  /* x */",
            ),
        ),
    ),
    Mutation(
        name="wire_renamed",
        language=HDLType.VERILOG,
        functional=False,
        edits=(
            Edit(
                file=SWITCH_MATRIX,
                old="N1BEG0_input",
                new="n1beg0_sel_in",
                replace_all=True,
            ),
        ),
    ),
    Mutation(
        name="port_connections_reordered",
        language=HDLType.VERILOG,
        functional=False,
        edits=(Edit(file=SWITCH_MATRIX, old=MUX_PORTS, new=MUX_PORTS_REVERSED),),
    ),
    Mutation(
        name="latch_instances_reordered",
        language=HDLType.VERILOG,
        functional=False,
        edits=(
            Edit(
                file=CONFIG_MEM,
                old=f"{LATCH_BIT24}\n{LATCH_BIT23}",
                new=f"{LATCH_BIT23}\n{LATCH_BIT24}",
            ),
        ),
    ),
    Mutation(
        name="latch_instances_renamed",
        language=HDLType.VERILOG,
        functional=False,
        edits=(
            Edit(
                file=CONFIG_MEM,
                old="config_latch Inst_Frame",
                new="config_latch cfg_frame",
                replace_all=True,
            ),
        ),
    ),
    Mutation(
        name="state_register_renamed",
        language=HDLType.VERILOG,
        functional=False,
        edits=(Edit(file=BEL, old="LUT_flop", new="lut_state_q", replace_all=True),),
    ),
    Mutation(
        name="flop_as_ternary",
        language=HDLType.VERILOG,
        functional=False,
        edits=(
            Edit(
                file=BEL,
                old=FLOP,
                new="""    always @(posedge UserCLK)
        if (EN) LUT_flop <= SR ? c_reset_value : LUT_out;
""",
            ),
        ),
    ),
    Mutation(
        name="models_pack_cell_as_logic",
        language=HDLType.VERILOG,
        functional=False,
        edits=(Edit(file=SWITCH_MATRIX, old=MUX_INSTANCE, new=MUX_AS_LOGIC),),
    ),
    Mutation(
        name="vhdl_mux_input_order",
        language=HDLType.VHDL,
        functional=True,
        edits=(
            Edit(
                file=VHDL_SWITCH_MATRIX,
                old="N1BEG0_input <= J_l_CD_END1 & JW2END3 &",
                new="N1BEG0_input <= JW2END3 & J_l_CD_END1 &",
            ),
        ),
    ),
    Mutation(
        name="vhdl_latch_bits_swapped",
        language=HDLType.VHDL,
        functional=True,
        edits=swap(VHDL_CONFIG_MEM, "Q => ConfigBits(242),", "Q => ConfigBits(243),"),
    ),
    Mutation(
        name="vhdl_signal_renamed",
        language=HDLType.VHDL,
        functional=False,
        edits=(
            Edit(
                file=VHDL_SWITCH_MATRIX,
                old="N1BEG0_input",
                new="n1beg0_sel_in",
                replace_all=True,
            ),
        ),
    ),
    Mutation(
        name="vhdl_state_register_renamed",
        language=HDLType.VHDL,
        functional=False,
        edits=(
            Edit(file=VHDL_BEL, old="LUT_flop", new="lut_state_q", replace_all=True),
        ),
    ),
]


def apply_edits(project: Path, edits: tuple[Edit, ...]) -> None:
    """Apply `edits` to `project`, failing if a target string is absent or ambiguous."""
    for edit in edits:
        path = project / edit.file
        text = path.read_text()
        count = text.count(edit.old)
        assert count == 1 or (edit.replace_all and count > 0), (
            f"{edit.old!r} occurs {count} times in {path}"
        )
        path.write_text(text.replace(edit.old, edit.new))


def _run_mutation(
    mutation: Mutation,
    reference: Path,
    models_pack: Path,
    case_root: Path,
) -> tuple[Mutation, list[EquivalenceFailure]]:
    """Copy `reference`, apply `mutation`, and return its equivalence failures."""
    mutated = case_root / reference.name
    shutil.copytree(reference, mutated, symlinks=True)
    apply_edits(mutated, mutation.edits)
    failures = check_rtl_equivalence(
        reference=reference,
        regenerated=mutated,
        models_pack=models_pack,
        language=mutation.language,
        top="eFPGA_top",
        work_dir=case_root / "equivalence",
    )
    return mutation, failures


@pytest.mark.parametrize(
    ("language", "functional_filter"),
    [
        pytest.param(HDLType.VERILOG, True, id="verilog-functional"),
        pytest.param(HDLType.VERILOG, False, id="verilog-cosmetic"),
        pytest.param(HDLType.VHDL, None, id="vhdl"),
    ],
)
def test_checker_verdict(
    language: HDLType,
    functional_filter: bool | None,
    config_path: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The checker reports each mutation in the batch iff it changes behaviour.

    Grouping by language parses the reference (`gold`) design and populates the
    per-file source cache once per batch, then checks mutations concurrently.
    """
    project_name = REFERENCE_PROJECT_NAMES[language]
    configured = {
        project.name: project.path
        for project in load_reference_projects_config(config_path)
    }
    if project_name not in configured:
        raise LookupError(
            f"Reference project {project_name} is not in {config_path}. The "
            "mutation tests edit its RTL; use the default FABulous-demo-projects "
            "or deselect rtl_equivalence_mutation_test.py."
        )
    reference = configured[project_name]
    models_pack = MODELS_PACKS[language]
    monkeypatch.setenv("FAB_PROJ_DIR", str(reference))
    monkeypatch.setenv("FAB_PROJ_LANG", language.upper())
    init_context(reference)

    # Warm the shared gold design and per-file source caches once on the main thread.
    parse_project_cached(
        project=reference,
        models_pack=reference / models_pack,
        language=language,
        top="eFPGA_top",
        tag="gold",
    )

    mutations = [
        m
        for m in MUTATIONS
        if m.language == language
        and (functional_filter is None or m.functional is functional_filter)
    ]
    max_workers = min(4, len(mutations), os.cpu_count() or 1)
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        results = list(
            pool.map(
                lambda m: _run_mutation(m, reference, models_pack, tmp_path / m.name),
                mutations,
            )
        )

    mismatches = [
        (mutation.name, mutation.functional, failures)
        for mutation, failures in results
        if bool(failures) != mutation.functional
    ]
    assert not mismatches, "\n".join(
        f"{name}: expected functional={expected}, got failures={failures}"
        for name, expected, failures in mismatches
    )
