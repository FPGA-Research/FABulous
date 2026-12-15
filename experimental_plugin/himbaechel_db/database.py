"""Adapt nextpnr's dbgen API to the FABulous Himbächel microarchitecture."""

import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING

from fabulous.custom_exception import PluginError

_HIMBAECHEL_SOURCE = Path(__file__).resolve().parent / "_nextpnr" / "himbaechel"
_CONSTIDS = Path(__file__).resolve().parent / "constids.inc"

try:
    from ._nextpnr.himbaechel.himbaechel_dbgen.chip import (
        CellTiming,
        Chip,
        ClockEdge,
        NodeWire,
        PinType,
        TimingValue,
    )
except ModuleNotFoundError as exc:
    if (_HIMBAECHEL_SOURCE / "himbaechel_dbgen" / "chip.py").is_file():
        raise
    raise PluginError(
        "Check out nextpnr's himbaechel_dbgen with `uv run task himbaechel-dbgen`."
    ) from exc

if TYPE_CHECKING:
    from ._nextpnr.himbaechel.himbaechel_dbgen.bba import BBAWriter
    from ._nextpnr.himbaechel.himbaechel_dbgen.chip import BelData, TileType

__all__ = [
    "PIP_CLASS",
    "CellTiming",
    "ClockEdge",
    "FabulousChip",
    "PinType",
    "TimingValue",
]

PIP_CLASS = "switch_matrix"
_UARCH = "FABulous"
_SPEED_GRADE = "DEFAULT"
_CONTEXT_COUNT = 1
_BEL_CONTEXT = 0
_PIN_FLAG_SHARED = 2
_NULL_REL_SLICE = (0, 0)
_NULL_REL_PTR = (0,)


@dataclass(frozen=True)
class _ExtraData:
    """Flat `u32` words for a chip or tile extra-data POD."""

    words: tuple[int, ...]

    def serialise_lists(self, _label: str, _writer: "BBAWriter") -> None:
        """Write nothing, because the words reference no lists."""

    def serialise(self, _label: str, writer: "BBAWriter") -> None:
        """Write each word as one `u32`."""
        for word in self.words:
            writer.u32(word)


@dataclass
class _BelExtraData:
    """The `Bel_extra_data_POD` of one BEL, holding its pin flags."""

    pin_flags: list[tuple[int, int]] = field(default_factory=list)

    def serialise_lists(self, label: str, writer: "BBAWriter") -> None:
        """Write the `Bel_pin_flag_POD` array."""
        writer.label(f"{label}_pin_flags")
        for pin, flags in self.pin_flags:
            writer.u32(pin)
            writer.u32(flags)

    def serialise(self, label: str, writer: "BBAWriter") -> None:
        """Write the BEL context and the slice over its pin flags."""
        writer.u32(_BEL_CONTEXT)
        writer.slice(f"{label}_pin_flags", len(self.pin_flags))


class FabulousChip(Chip):
    """A chip with the package, timing and metadata expected by FABulous."""

    def __init__(
        self, *, name: str, width: int, height: int, pip_delay_ps: int
    ) -> None:
        super().__init__(_UARCH, name, width, height)
        self.strs.read_constids(str(_CONSTIDS))
        timing = self.set_speed_grades([_SPEED_GRADE])
        timing.set_pip_class(_SPEED_GRADE, PIP_CLASS, TimingValue(pip_delay_ps))
        self.package = self.create_package(_UARCH)

    def add_bel(
        self, tile: "TileType", name: str, bel_type: str, *, z: int
    ) -> "BelData":
        """Create a BEL with the FABulous pin metadata initialized."""
        bel = tile.create_bel(name, bel_type, z=z)
        bel.extra_data = _BelExtraData()
        return bel

    def add_pin(
        self,
        tile: "TileType",
        bel: "BelData",
        *,
        pin: str,
        wire: str,
        direction: PinType,
        shared: bool = False,
    ) -> None:
        """Attach a pin to a tile wire and record its FABulous flags."""
        metadata = bel.extra_data
        if not isinstance(metadata, _BelExtraData):
            raise TypeError(f"Create the BEL for pin {pin!r} with `add_bel`.")
        if not tile.has_wire(wire):
            tile.create_wire(wire)
        tile.add_bel_pin(bel, pin, wire, direction)
        metadata.pin_flags.append(
            (self.strs.id(pin).index, _PIN_FLAG_SHARED if shared else 0)
        )

    def add_cell_timing(self, variant: str) -> CellTiming:
        """Create the cell timing entry looked up by `variant`."""
        return self.timing.add_cell_variant(_SPEED_GRADE, variant)

    def set_tile_metadata(
        self,
        tile: "TileType",
        *,
        bel_count: int,
        port_counts: tuple[int, ...],
    ) -> None:
        """Set the FABulous tile resource counts."""
        tile.extra_data = _ExtraData(
            (
                bel_count,
                *port_counts,
                *_NULL_REL_SLICE,
                *_NULL_REL_SLICE,
                *_NULL_REL_PTR,
            )
        )

    def add_pad(self, *, tile_loc: str, wire: str, bel: str) -> None:
        """Expose a BEL pin in the FABulous package."""
        self.package.create_pad(f"{tile_loc}.{wire}", tile_loc, bel, "", 0)

    def add_fixed_node(self, wires: set[tuple[int, int, str]]) -> None:
        """Combine physically connected wires into one routing node."""
        self.add_node([NodeWire(x, y, wire) for x, y, wire in sorted(wires)])

    def to_bytes(self, *, bel_count: int) -> bytes:
        """Assemble the chip database in the format nextpnr loads."""
        bbasm = shutil.which("bbasm")
        if bbasm is None:
            raise PluginError("Put nextpnr's `bbasm` executable on PATH.")
        self.extra_data = _ExtraData((_CONTEXT_COUNT, bel_count, *_NULL_REL_SLICE))
        with TemporaryDirectory(prefix="fabulous-himbaechel-") as temporary:
            bba = Path(temporary) / "chipdb.bba"
            binary = bba.with_suffix(".bin")
            self.write_bba(str(bba))
            subprocess.run([bbasm, "-l", str(bba), str(binary)], check=True)
            return binary.read_bytes()
