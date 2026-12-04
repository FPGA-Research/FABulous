"""Fabric definition enumerations and constants.

This module defines various enumerations used throughout FABulous for fabric definition,
including I/O types, directions, sides, and configuration modes.
"""

from dataclasses import dataclass, field
from decimal import Decimal
from enum import Enum, StrEnum
from functools import total_ordering
from typing import NamedTuple, Self


class IO(Enum):
    """Enumeration for I/O port directions.

    Defines the direction of ports in fabric components:
    - INPUT: Input port
    - OUTPUT: Output port
    - INOUT: Bidirectional port
    - NULL: No connection/unused port
    """

    INPUT = "INPUT"
    OUTPUT = "OUTPUT"
    INOUT = "INOUT"
    NULL = "NULL"


@total_ordering
class Direction(Enum):
    """Enumeration for wire and port directions in the fabric.

    Members are declared in canonical order (NORTH, EAST, SOUTH, WEST, JUMP)
    and can be sorted.

    The directional flow of wires and ports:
    - NORTH: Northward direction
    - EAST: Eastward direction
    - SOUTH: Southward direction
    - WEST: Westward direction
    - JUMP: Local connections within a tile
    - SJUMP: One-way connections from a tile up to a supertile BEL
    """

    NORTH = "NORTH"
    EAST = "EAST"
    SOUTH = "SOUTH"
    WEST = "WEST"
    JUMP = "JUMP"
    SJUMP = "SJUMP"

    def __lt__(self, other: "Direction") -> bool:
        """Return `True` if `self` precedes `other` in definition order."""
        if not isinstance(other, Direction):
            return NotImplemented
        members = list(Direction)
        return members.index(self) < members.index(other)


class Side(StrEnum):
    """Enumeration for tile sides and placement.

    Defines the physical sides of tiles in the fabric:
    - NORTH: North side of tile
    - SOUTH: South side of tile
    - EAST: East side of tile
    - WEST: West side of tile
    - ANY: Any side (no specific placement)
    """

    NORTH = "N"
    SOUTH = "S"
    EAST = "E"
    WEST = "W"
    ANY = "ANY"

    @property
    def opposite(self) -> "Side":
        """Return the opposite side (e.g. NORTH → SOUTH)."""
        match self:
            case Side.NORTH:
                return Side.SOUTH
            case Side.SOUTH:
                return Side.NORTH
            case Side.EAST:
                return Side.WEST
            case Side.WEST:
                return Side.EAST
            case Side.ANY:
                return Side.ANY


class Origin(StrEnum):
    """Which corner of the fabric grid holds coordinate (0, 0).

    `BOTTOM_LEFT` is the convention FABulous 3.0 will use exclusively: row 0 is
    the south row and north is increasing y. `TOP_LEFT` is the pre-3.0
    convention, kept only so fabrics authored against it keep generating the
    output they did before, and is removed in 3.0 along with every branch that
    reads it.
    """

    TOP_LEFT = "top_left"
    BOTTOM_LEFT = "bottom_left"

    @property
    def north_step(self) -> int:
        """Return the grid y increment that moves one tile north.

        Consumers write `y + north_step` and work under either origin. Removing
        `TOP_LEFT` in 3.0 reduces this to the constant 1.
        """
        return 1 if self is Origin.BOTTOM_LEFT else -1


# Offset (dx, dy) of the tile whose UserCLKo feeds a tile's UserCLK, keyed by the
# side the clock enters. dy counts north steps rather than row indices, so it
# needs scaling by the grid's `north_step`; `user_clk_predecessor` does that.
USER_CLK_PREDECESSOR: dict[Side, tuple[int, int]] = {
    Side.SOUTH: (0, -1),
    Side.NORTH: (0, 1),
    Side.WEST: (-1, 0),
    Side.EAST: (1, 0),
}


def user_clk_predecessor(side: Side, *, north_step: int) -> tuple[int, int]:
    """Return the grid offset of the tile whose UserCLKo feeds a tile's UserCLK.

    Parameters
    ----------
    side : Side
        The side on which the clock enters each tile.
    north_step : int
        The `Origin.north_step` of the grid the offset indexes.

    Returns
    -------
    tuple[int, int]
        `(dx, dy)` to add to a tile's coordinate to reach its predecessor.
    """
    # `Side.ANY` is the one value with no ladder direction, and the parser
    # cannot produce it, so the lookup is left to fail on a programming error.
    dx, dy = USER_CLK_PREDECESSOR[side]
    return dx, dy * north_step


def grid_at[T](grid: list[list[T | None]], x: int, y: int) -> T | None:
    """Return `grid[y][x]`, or None when the coordinate is off the grid.

    Parameters
    ----------
    grid : list[list[T | None]]
        Row-major tile grid (fabric tiles or a supertile tileMap).
    x : int
        Column index.
    y : int
        Row index.

    Returns
    -------
    T | None
        The entry at (x, y), or None if out of bounds or empty.
    """
    if 0 <= y < len(grid) and 0 <= x < len(grid[y]):
        return grid[y][x]
    return None


class MultiplexerStyle(Enum):
    """Enumeration for multiplexer implementation styles.

    Defines how multiplexers are implemented in the fabric:
    - CUSTOM:  Custom multiplexer implementations which instantiate a
               custom multiplexer layout.
    - GENERIC: Generic/standard multiplexer implementations which uses behavioral
               modeling and will use standard cells in the physical implementation.
    """

    CUSTOM = "CUSTOM"
    GENERIC = "GENERIC"


class ConfigBitMode(Enum):
    """Enumeration for configuration bit access modes.

    Defines how configuration bits are accessed and programmed:
    - FRAME_BASED: Frame-based configuration
    - FLIPFLOP_CHAIN: Flip-flop chain configuration
    """

    FRAME_BASED = "FRAME_BASED"
    FLIPFLOP_CHAIN = "FLIPFLOP_CHAIN"


class HDLType(StrEnum):
    """Enumeration for HDLs supported by FABulous.

    This enumeration includes the following values:
    - VERILOG: Verilog HDL
    - VHDL: VHDL HDL
    - SYSTEM_VERILOG: SystemVerilog HDL
    """

    VERILOG = "verilog"
    VHDL = "vhdl"
    SYSTEM_VERILOG = "system_verilog"


class PnRTool(StrEnum):
    """Enumeration for the place-and-route tools FABulous can model.

    Names of the built-in place-and-route model backends. The plugin registry
    is keyed by plain `str`, so a plugin may register a backend whose name is
    not listed here.

    This enumeration includes the following values:
    - NEXTPNR: nextpnr's generic/viaduct FABulous architecture
    """

    NEXTPNR = "nextpnr"


class FABulousAttribute(StrEnum):
    """Enumeration for FABulous attributes in the HDL.

    This enumeration includes the following values:
    - EXTERNAL: External attribute
    - SHARED_PORT: Shared port attribute
    - GLOBAL: Global attribute
    - USER_CLK: User clock attribute
    - CONFIG_BIT: Configuration bit attribute
    """

    EXTERNAL = "EXTERNAL"
    SHARED_PORT = "SHARED_PORT"
    GLOBAL = "GLOBAL"
    USER_CLK = "USER_CLK"
    CONFIG_BIT = "CONFIG_BIT"


class PinSortMode(StrEnum):
    """Enumeration for pin sorting modes."""

    BUS_MAJOR = "bus_major"
    BIT_MINOR = "bit_minor"
    CUSTOM = "custom"


class ExpandMode(StrEnum):
    """Wire range and naming that `Port.expand_port_info` produces."""

    ALL = "all"
    ALL_INDEXED = "allIndexed"
    TOP = "Top"
    TOP_INDEXED = "TopIndexed"
    AUTO_TOP = "AutoTop"
    AUTO_TOP_INDEXED = "AutoTopIndexed"
    SWITCH_MATRIX = "SwitchMatrix"
    SWITCH_MATRIX_INDEXED = "SwitchMatrixIndexed"
    AUTO_SWITCH_MATRIX = "AutoSwitchMatrix"
    AUTO_SWITCH_MATRIX_INDEXED = "AutoSwitchMatrixIndexed"


@dataclass
class PinOrderConfig:
    """Container describing pin ordering constraints for a segment."""

    min_distance: int | None = None
    max_distance: int | None = None
    pins: list[str | int] = field(default_factory=list)
    sort_mode: PinSortMode = PinSortMode.BUS_MAJOR
    reverse_result: bool = False

    def __call__(self, pins: list[str | int]) -> Self:
        """Bind a concrete pin list to this configuration instance."""
        self.pins = pins
        return self

    def to_dict(self) -> dict:
        """Return a serialisable dictionary representation."""
        pins = list(self.pins)
        return {
            "min_distance": self.min_distance,
            "max_distance": self.max_distance,
            "pins": pins,
            "sort_mode": str(self.sort_mode),
            "reverse_result": self.reverse_result,
        }


class FeatureType(StrEnum):
    """Enumeration for feature types used in configuration ports.

    Defines how configuration features are encoded:
    - ENUMERATE: Sequential enumeration
    - INIT: Initialization value
    - ONE_HOT: One-hot encoding
    - FEATURE_MAP: Feature map encoding
    """

    ENUMERATE = "ENUMERATE"
    INIT = "INIT"
    ONE_HOT = "ONE_HOT"
    FEATURE_MAP = "FEATURE_MAP"


class FeatureValue(NamedTuple):
    """Named tuple representing a feature value for configuration.

    Attributes
    ----------
    name : str
        The name of the feature
    value : int | None
        The value of the feature, or None if undefined
    """

    name: str
    value: int | None

    def value_as_bitstring(self) -> str:
        """Convert the feature value to a bitstring representation.

        Returns
        -------
        str
            A bitstring representation of the value, or 'x' if value is None.

        Raises
        ------
        ValueError
            If the value is not None or an integer.
        """
        if self.value is None:
            return "x"
        if isinstance(self.value, int):
            return f"{self.value:01b}"
        raise ValueError(f"Invalid value type: {type(self.value)} for {self.name}")


class TileSize(NamedTuple):
    """Named tuple representing the size of a tile."""

    width: Decimal
    height: Decimal


# Constant sources a switch matrix always declares as mux inputs. Names starting
# with "GND" tie to logic 0, the rest to logic 1.
SWITCH_MATRIX_CONSTANTS: tuple[str, ...] = (
    "GND0",
    "GND",
    "VCC0",
    "VCC",
    "VDD0",
    "VDD",
)


# What the bitstream format fixes. `Fabric` rejects any other value, so these are
# not configurable; they are named here so the model, the parser and the
# standalone tile flow cannot drift apart.
FRAME_BITS_PER_ROW = 32
"""`FrameData` lines per frame."""

MAX_FRAMES_PER_COL = 20
"""`FrameStrobe` lines per tile column."""

FRAME_SELECT_WIDTH = 5
"""Width of the frame select field of a bitstream word."""

ROW_SELECT_WIDTH = 5
"""Width of the row select field of a bitstream word."""

DESYNC_FLAG = 20
"""Bit position of the desynchronise flag in a bitstream word."""

MAX_FABRIC_ROWS = 32
"""Rows a fabric may have, bounded by the row select field."""

MAX_FABRIC_COLUMNS = 32
"""Columns a fabric may have, bounded by the frame select field."""

# What a fabric definition may set, and what it gets when it does not.
DEFAULT_FABRIC_NAME = "eFPGA"
DEFAULT_NUMBER_OF_ROWS = 15
DEFAULT_NUMBER_OF_COLUMNS = 15
DEFAULT_CONFIG_BIT_MODE = ConfigBitMode.FRAME_BASED
DEFAULT_PACKAGE = "use work.my_package.all"
DEFAULT_SWITCH_MATRIX_DELAY = 80
DEFAULT_MULTIPLEXER_STYLE = MultiplexerStyle.CUSTOM
DEFAULT_NUMBER_OF_BRAMS = 10
DEFAULT_SUPER_TILE_ENABLE = True
DEFAULT_DISABLE_USER_CLK = False
DEFAULT_USER_CLK_SIDE = Side.SOUTH
DEFAULT_MULTI_CLK_DOMAINS = False
DEFAULT_SYNC_HEADER_HEX = "00AAFF01000000010000000000000000FAB0FAB1"
