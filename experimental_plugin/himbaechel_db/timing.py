"""Expand conditional BEL timing arcs into Himbächel cell timing variants."""

from itertools import product

from fabulous.custom_exception import PluginError
from fabulous.fabric_cad.timing_model.models import (
    BelClockTiming,
    BelClockToOutTiming,
    BelDelayTiming,
    BelSetupHoldTiming,
    BelTiming,
    BelTimingArc,
)

from ._nextpnr.himbaechel.himbaechel_dbgen.chip import (
    CellTiming,
    ClockEdge,
    TimingValue,
)
from .database import FabulousChip

_PACKED_PIN_TO_BEL_PIN = {("FABULOUS_LC", "Q"): "O"}


def _ps(ns: float) -> TimingValue:
    """Convert a delay in ns to a dbgen timing value in ps."""
    return TimingValue(round(ns * 1000))


def _required_features(condition: str | None) -> dict[str, bool]:
    """Return the feature values in `condition`, dropping `PORT?` predicates.

    An arc on an unconnected port carries no path, so `PORT?` needs no variant.
    """
    required: dict[str, bool] = {}
    for predicate in condition.split("&") if condition else ():
        if predicate.endswith("?"):
            continue
        feature, _, value = predicate.partition("=")
        if value not in ("0", "1"):
            raise PluginError(
                f"The Himbächel exporter cannot express condition {predicate!r}."
            )
        required[feature] = value == "1"
    return required


def _variant_name(cell_type: str, features: dict[str, bool]) -> str:
    """Name a variant by its cell type and enabled features, sorted."""
    return cell_type + "".join(
        f"_{name}" for name in sorted(features) if features[name]
    )


def _add_arc(cell: CellTiming, cell_type: str, arc: BelTimingArc) -> None:
    """Write one arc. Register arcs already mark their clock pin in dbgen."""
    match arc:
        case BelDelayTiming():
            cell.add_comb_arc(arc.source, arc.sink, _ps(arc.delay))
        case BelSetupHoldTiming():
            cell.add_setup_hold(
                arc.clock, arc.port, ClockEdge.RISING, _ps(arc.setup), _ps(arc.hold)
            )
        case BelClockToOutTiming():
            pin = _PACKED_PIN_TO_BEL_PIN.get((cell_type, arc.port), arc.port)
            cell.add_clock_out(arc.clock, pin, ClockEdge.RISING, _ps(arc.delay))
        case BelClockTiming():
            pass


def add_cell_timing(chip: FabulousChip, cell_type: str, timing: BelTiming) -> None:
    """Add one variant per combination of the features the arcs depend on."""
    if not timing.arcs:
        return
    arcs = [(arc, _required_features(arc.condition)) for arc in timing.arcs]
    names = sorted({name for _, required in arcs for name in required})
    for values in product((False, True), repeat=len(names)):
        features = dict(zip(names, values, strict=True))
        cell = chip.add_cell_timing(_variant_name(cell_type, features))
        for arc, required in arcs:
            if required.items() <= features.items():
                _add_arc(cell, cell_type, arc)
