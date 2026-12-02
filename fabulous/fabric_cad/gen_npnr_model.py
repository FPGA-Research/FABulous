"""Nextpnr model generation for FABulous FPGA fabrics.

This module provides functionality to generate nextpnr models from FABulous fabric
definitions. The nextpnr model includes detailed descriptions of programmable
interconnect points (PIPs), basic elements of logic (BELs), and routing resources needed
for place-and-route operations.

The generated models enable nextpnr to understand the fabric architecture and perform
placement and routing for user designs.
"""

import string

from fabulous.custom_exception import InvalidState
from fabulous.fabric_cad.timing_model.FABulous_timing_model_interface import (
    FABulousTimingModelInterface,
)
from fabulous.fabric_cad.timing_model.models import (
    BelClockTiming,
    BelClockToOutTiming,
    BelDelayTiming,
    BelSetupHoldTiming,
    BelTiming,
    TimingModelTarget,
)
from fabulous.fabric_definition.bel import Bel
from fabulous.fabric_definition.fabric import Fabric

# Clock arrival time (ns) at a flop, written per BEL in bel.v3.txt. Identical
# everywhere until characterisation exists, so zero skew: only differences
# between flops produce skew.
CLOCK_DELAY = 1.0

# Base delay (ns) for nextpnr's placement heuristic (placement_estimate.txt).
# Static until a real timing model exists; reproduces nextpnr's old default.
BASE_DELAY_DEFAULT = 3.0

# Extra nextpnr tunables written to placement_estimate.txt. Values reproduce
# nextpnr's historical hardcoded defaults, so P&R behaviour is unchanged.
DELAY_EPSILON = 0.25
RIPUP_PENALTY = 0.5
CARRY_PREDICT_DELAY = 0.5

# Arbitrary placeholder pip delay used when no delay_model is supplied.
DUMMY_PIP_DELAY = 8

# Nanoseconds per unit of the pips.txt delay column. 0.05 reproduces nextpnr's
# historical hardcoded factor; a delay_model emitting real nanoseconds would
# set this to 1.0.
PIP_DELAY_SCALE = 0.05

PLACEMENT_ESTIMATE_TEXT: str = (
    "\n".join(
        [
            f"delayScale={BASE_DELAY_DEFAULT}",
            f"delayOffset={BASE_DELAY_DEFAULT}",
            f"delayEpsilon={DELAY_EPSILON}",
            f"ripupPenalty={RIPUP_PENALTY}",
            f"carryPredictDelay={CARRY_PREDICT_DELAY}",
            f"pipDelayScale={PIP_DELAY_SCALE}",
        ]
    )
    + "\n"
)


def _bel_timing_lines(timing: BelTiming) -> list[str]:
    """Serialize characterized BEL timing arcs into `bel.v3` lines.

    Parameters
    ----------
    timing : BelTiming
        Timing arcs returned by the timing-model interface.

    Returns
    -------
    list[str]
        Serialized nextpnr timing-arc lines.

    Raises
    ------
    TypeError
        If `timing` contains an unsupported arc object.
    """
    lines = []
    for arc in timing.arcs:
        condition = f",{arc.condition}" if arc.condition is not None else ""
        if isinstance(arc, BelClockTiming):
            lines.append(f"Clock,{arc.clock}{condition}")
        elif isinstance(arc, BelDelayTiming):
            lines.append(f"Delay,{arc.source},{arc.sink},{arc.delay}{condition}")
        elif isinstance(arc, BelSetupHoldTiming):
            lines.append(
                f"SetupHold,{arc.port},{arc.clock},{arc.setup},{arc.hold}{condition}"
            )
        elif isinstance(arc, BelClockToOutTiming):
            lines.append(f"ClkToOut,{arc.port},{arc.clock},{arc.delay}{condition}")
        else:
            raise TypeError(f"Unsupported BEL timing arc: {arc!r}")
    return lines


def belLines(
    bel: Bel,
    letter: str,
    x: int,
    y: int,
    bel_timing: BelTiming | None = None,
) -> tuple[str, list[str], list[str], list[str]]:
    """Build the bel.txt line, bel.v2/bel.v3 blocks and `set_io` lines of a BEL.

    The bel.v3 block carries timing arcs only from `bel_timing`.
    """
    cType = bel.name
    if bel.name in ("LUT4c_frame_config", "LUT4c_frame_config_dffesr"):
        cType = "FABULOUS_LC"
    bel_inputs = [p.name for p in bel.input_ports]
    bel_outputs = [p.name for p in bel.output_ports]
    v1_line = (
        f"X{x}Y{y},X{x},Y{y},{letter},{cType},{','.join(bel_inputs + bel_outputs)}"
    )
    inputs = [p.removeprefix(bel.prefix) for p in bel_inputs]
    outputs = [p.removeprefix(bel.prefix) for p in bel_outputs]

    def block(timing: bool) -> list[str]:
        """Build one block with optional timing information.

        Parameters
        ----------
        timing : bool
            Whether to include timing arcs in the block.

        Returns
        -------
        list[str]
            Serialized BEL block lines.
        """
        lines = [f"BelBegin,X{x}Y{y},{letter},{cType},{bel.prefix}"]
        for inp, stripped in zip(bel_inputs, inputs, strict=True):
            lines.append(f"I,{stripped},X{x}Y{y}.{inp}")
        for outp, stripped in zip(bel_outputs, outputs, strict=True):
            lines.append(f"O,{stripped},X{x}Y{y}.{outp}")
        for feat, _cfg in sorted(bel.belFeatureMap.items(), key=lambda x: x[0]):
            lines.append(f"CFG,{feat}")
        if timing and bel_timing is not None:
            lines.extend(_bel_timing_lines(bel_timing))
        if bel.withUserCLK:
            # only v3 carries the arrival time; v2 uses nextpnr's default
            lines.append(f"GlobalClk,{CLOCK_DELAY}" if timing else "GlobalClk")
        lines.append("BelEnd")
        return lines

    v2_lines = block(timing=False)
    v3_lines = block(timing=True)

    constrain_lines = (
        [f"set_io Tile_X{x}Y{y}_{letter} Tile_X{x}Y{y}.{letter}"] if bel.is_io else []
    )

    return v1_line, v2_lines, v3_lines, constrain_lines


def genNextpnrModel(
    fabric: Fabric,
    delay_model: FABulousTimingModelInterface | None = None,
    *,
    target: TimingModelTarget = TimingModelTarget.BOTH,
) -> tuple[str, str, str, str, str]:
    """Generate the fabric's nextpnr model.

    Parameters
    ----------
    fabric : Fabric
        Fabric object containing tile information.
    delay_model : FABulousTimingModelInterface | None
        Timing model interface to provide delay information, by default None.
    target : TimingModelTarget
        Expensive timing calculations to perform when `delay_model` is supplied.

    Returns
    -------
    tuple[str, str, str, str, str]
        - pipStr: A string with tile-internal and tile-external pip descriptions.
        - belStr: A string with old style BEL definitions.
        - belv2Str: A string with new style BEL definitions.
        - belv3Str: A string with new style BEL definitions including timing.
        - constrainStr: A string with constraint definitions.

    Raises
    ------
    InvalidState
        If a wire in a tile points to an invalid tile outside the fabric bounds.
    ValueError
        If a supertile is placed where the fabric grid holds no tile.
    """
    target = TimingModelTarget(target)
    pipStr = []
    belStr = []
    belv2Str = []
    belv3Str = []
    belStr.append(
        f"# BEL descriptions: top left corner Tile_X0Y0,"
        f" bottom right Tile_X{fabric.numberOfColumns}Y{fabric.numberOfRows}"
    )
    belv2Str.append(
        f"# BEL descriptions: top left corner Tile_X0Y0, "
        f"bottom right Tile_X{fabric.numberOfColumns}Y{fabric.numberOfRows}"
    )
    belv3Str.append(
        f"# BEL descriptions: top left corner Tile_X0Y0, "
        f"bottom right Tile_X{fabric.numberOfColumns}Y{fabric.numberOfRows}"
    )
    constrainStr = []

    for y, row in enumerate(fabric.tile):
        for x, tile in enumerate(row):
            if tile is None:
                continue
            pipStr.append(f"#Tile-internal pips on tile X{x}Y{y}:")
            for source, sinkList in tile.switch_matrix.connections.items():
                for sink in dict.fromkeys(sinkList):
                    delay: float = DUMMY_PIP_DELAY
                    if delay_model is not None and target in (
                        TimingModelTarget.PIPS,
                        TimingModelTarget.BOTH,
                    ):
                        delay = delay_model.pip_delay(tile.name, sink, source)
                    pipStr.append(
                        f"X{x}Y{y},{sink},X{x}Y{y},{source},{delay},{sink}.{source}"
                    )

            pipStr.append(f"#Tile-external pips on tile X{x}Y{y}:")
            for wire in tile.wireList:
                xDst = x + wire.x_offset
                yDst = y + wire.y_offset
                if (not (0 <= xDst <= fabric.numberOfColumns)) or (
                    not (0 <= yDst <= fabric.numberOfRows)
                ):
                    raise InvalidState(
                        f"Wire {wire} in tile X{x}Y{y} points to an invalid tile "
                        f"X{xDst}Y{yDst}. "
                        "Please check your tile CSV file for unmatching wires/offsets!"
                    )

                delay: float = DUMMY_PIP_DELAY
                if delay_model is not None and target in (
                    TimingModelTarget.PIPS,
                    TimingModelTarget.BOTH,
                ):
                    delay = delay_model.pip_delay(
                        tile.name,
                        wire.source,
                        wire.destination,
                    )
                pipStr.append(
                    f"X{x}Y{y},{wire.source},"
                    f"X{x + wire.x_offset}Y{y + wire.y_offset},{wire.destination},"
                    f"{delay},"
                    f"{wire.source}.{wire.destination}"
                )

            # BEL definitions: legacy v1, and new-style v2 / v3 (with timing arcs).
            belStr.append(f"#Tile_X{x}Y{y}")
            belv2Str.append(f"#Tile_X{x}Y{y}")
            belv3Str.append(f"#Tile_X{x}Y{y}")
            for i, bel in enumerate(tile.bels):
                letter = string.ascii_uppercase[i]
                timing = None
                if delay_model is not None and target in (
                    TimingModelTarget.BELS,
                    TimingModelTarget.BOTH,
                ):
                    timing = delay_model.bel_timing(tile.name, bel)
                v1_line, v2_lines, v3_lines, constrain_lines = belLines(
                    bel, letter, x, y, timing
                )
                belStr.append(v1_line)
                belv2Str.extend(v2_lines)
                belv3Str.extend(v3_lines)
                constrainStr.extend(constrain_lines)

    # Supertile BEL and switch-matrix PIP emission.
    # SJUMP PIPs live in tile.wireList (added by Fabric.__post_init__) and are
    # already emitted by the per-tile loop above.
    for base_fx, base_fy, super_tile in fabric.iter_super_tile_placements():
        if not super_tile.bels and super_tile.supertile_matrix_dir is None:
            continue

        tx_local, ty_local = super_tile.get_master_tile_coords()
        ftx = base_fx + tx_local
        fty = base_fy + ty_local

        master_tile = fabric.tile[fty][ftx]
        if master_tile is None:
            raise ValueError(
                f"SuperTile {super_tile.name} is placed at X{ftx}Y{fty}, "
                "but the fabric grid holds no tile there."
            )
        bel_offset = len(master_tile.bels)
        belStr.append(f"#SuperTile_{super_tile.name}_X{ftx}Y{fty}")
        belv2Str.append(f"#SuperTile_{super_tile.name}_X{ftx}Y{fty}")
        belv3Str.append(f"#SuperTile_{super_tile.name}_X{ftx}Y{fty}")
        for i, bel in enumerate(super_tile.bels):
            letter = string.ascii_uppercase[bel_offset + i]
            timing = None
            if delay_model is not None and target in (
                TimingModelTarget.BELS,
                TimingModelTarget.BOTH,
            ):
                timing = delay_model.bel_timing(master_tile.name, bel)
            v1_line, v2_lines, v3_lines, constrain_lines = belLines(
                bel, letter, ftx, fty, timing
            )
            belStr.append(v1_line)
            belv2Str.extend(v2_lines)
            belv3Str.extend(v3_lines)
            constrainStr.extend(constrain_lines)

        if super_tile.switch_matrix is not None:
            for sink, sources in super_tile.switch_matrix.connections.items():
                for src in dict.fromkeys(sources):
                    delay: float = DUMMY_PIP_DELAY
                    if delay_model is not None and target in (
                        TimingModelTarget.PIPS,
                        TimingModelTarget.BOTH,
                    ):
                        delay = delay_model.pip_delay(super_tile.name, sink, src)
                    pipStr.append(
                        f"X{ftx}Y{fty},{src},X{ftx}Y{fty},{sink},{delay},{src}.{sink}"
                    )

    return (
        "\n".join(pipStr),
        "\n".join(belStr),
        "\n".join(belv2Str),
        "\n".join(belv3Str),
        "\n".join(constrainStr),
    )


def generate_nextpnr_model(
    fabric: Fabric,
    delay_model: FABulousTimingModelInterface | None = None,
    target: TimingModelTarget = TimingModelTarget.BOTH,
) -> dict[str, str | bytes]:
    """Build the nextpnr model as a mapping of file name to file content.

    This is the `PnRModelProvider.generate` entry point for the nextpnr
    backend. With a `delay_model`, the delays `target` selects are
    characterized: pip delays land in `pips.txt` and BEL timing arcs in
    `bel.v3.txt`. Anything not selected keeps its untimed default.

    Parameters
    ----------
    fabric : Fabric
        Fabric object containing tile information.
    delay_model : FABulousTimingModelInterface | None
        Timing model interface providing real delays. Defaults to None,
        which generates an untimed model.
    target : TimingModelTarget
        Which delays to take from `delay_model`: pips, BELs, or both.
        Defaults to both. Ignored without a delay model.

    Returns
    -------
    dict[str, str | bytes]
        The model's file names, relative to the output directory, mapped to
        their content.
    """
    pip_str, bel_str, bel_v2_str, bel_v3_str, constrain_str = genNextpnrModel(
        fabric, delay_model, target=target
    )
    return {
        "pips.txt": pip_str,
        "bel.txt": bel_str,
        "bel.v2.txt": bel_v2_str,
        "bel.v3.txt": bel_v3_str,
        "template.pcf": constrain_str,
        "placement_estimate.txt": PLACEMENT_ESTIMATE_TEXT,
    }
