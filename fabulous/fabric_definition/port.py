"""Port class hierarchy for FPGA fabric.

This module contains the port class hierarchy for representing different types of ports
in the FPGA fabric:
- Port: Base class for all port types
- TilePort: Port on a tile with side and termination information
- BelPort: Port on a BEL (Basic Element of Logic)
- SlicedPort: A sliced portion of another port
- SharedPort: A port shared between multiple BELs
- ConfigPort: A configuration port with features
"""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, NoReturn, Self

from fabulous.fabric_definition.define import (
    IO,
    Direction,
    ExpandMode,
    FeatureType,
    FeatureValue,
    Side,
)

if TYPE_CHECKING:
    from fabulous.fabric_definition.tile import Tile

NULL_PORT_NAME = "NULL"


def _expand_bus(name: str, width: int) -> list[str]:
    """Expand a bus name across its bit width."""
    return [name] if width == 1 else [f"{name}[{i}]" for i in range(width)]


class Port:
    """Base class for all port types.

    Parameters
    ----------
    name : str
        The name of the port.
    io_direction : IO
        The I/O direction (INPUT, OUTPUT, INOUT).
    width : int
        The bit width of the port.
    is_clock : bool
        Whether the port carries a clock. Defaults to False.
    is_global : bool
        Whether the port is driven by a fabric-wide signal, such as the global
        user clock, rather than a locally generated one. Defaults to False.
    net : str
        The net the port belongs to. Defaults to "", the global net.

    Attributes
    ----------
    name : str
        The name of the port.
    io_direction : IO
        The I/O direction (INPUT, OUTPUT, INOUT).
    width : int
        The bit width of the port.
    is_clock : bool
        Whether the port carries a clock. Defaults to False.
    is_global : bool
        Whether the port is driven by a fabric-wide signal, such as the global
        user clock, rather than a locally generated one. Defaults to False.
    net : str
        The net the port belongs to. Defaults to "", the global net.
    """

    name: str
    io_direction: IO
    width: int
    is_clock: bool = False
    is_global: bool = False
    net: str = ""

    def __init__(
        self,
        name: str,
        io_direction: IO,
        width: int,
        is_clock: bool = False,
        is_global: bool = False,
        net: str = "",
    ) -> None:
        object.__setattr__(self, "name", name)
        object.__setattr__(self, "io_direction", io_direction)
        object.__setattr__(self, "width", width)
        object.__setattr__(self, "is_clock", is_clock)
        object.__setattr__(self, "is_global", is_global)
        object.__setattr__(self, "net", net)
        self._validate()

    def _validate(self) -> None:
        """Validate core port attributes."""
        if self.width <= 0:
            raise ValueError(f"Width must be greater than 0, got {self.width}")
        if not isinstance(self.io_direction, IO):
            raise TypeError(
                f"io_direction must be an instance of IO, got {type(self.io_direction)}"
            )
        if not isinstance(self.name, str):
            raise TypeError(f"name must be a string, got {type(self.name)}")
        if not isinstance(self.is_clock, bool):
            raise TypeError(f"is_clock must be a bool, got {type(self.is_clock)}")
        if not isinstance(self.is_global, bool):
            raise TypeError(f"is_global must be a bool, got {type(self.is_global)}")

    def __setattr__(self, name: str, value: object) -> NoReturn:
        """Reject attribute mutation on immutable ports."""
        raise AttributeError(f"{type(self).__name__} is immutable")

    def __repr__(self) -> str:
        """Return a string representation of the port."""
        return (
            f"{type(self).__name__}"
            f"({self.io_direction.value} {self.name}[{self.width - 1}:0])"
        )

    @property
    def is_input(self) -> bool:
        """Whether the port is an input. An INOUT port is not an input."""
        return self.io_direction == IO.INPUT

    @property
    def is_output(self) -> bool:
        """Whether the port is an output. An INOUT port is not an output."""
        return self.io_direction == IO.OUTPUT

    @property
    def is_inout(self) -> bool:
        """Whether the port is bidirectional."""
        return self.io_direction == IO.INOUT

    @property
    def name_is_null(self) -> bool:
        """Whether the port name is the NULL placeholder.

        Only the port's own name is considered. A wire's `source_name` and
        `destination_name` are NULL independently of it and of each other.
        """
        return self.name == NULL_PORT_NAME

    def expand(self) -> list[str]:
        """Expand the port name into a list of strings based on the width.

        Returns
        -------
        list[str]
            A list of expanded port names.
        """
        return _expand_bus(self.name, self.width)

    def __eq__(self, other: object, /) -> bool:
        """Check equality with another object."""
        return self is other

    def __hash__(self) -> int:
        """Return the hash value."""
        return id(self)

    def serialize(self) -> dict:
        """Serialize the port to a dictionary."""
        return {
            "name": self.name,
            "io_direction": self.io_direction.value,
            "width": self.width,
            "is_clock": self.is_clock,
            "is_global": self.is_global,
            "net": self.net,
        }


@dataclass(frozen=True, eq=False, repr=False)
class TilePort(Port):
    """TilePort represents a port on a tile with a side and termination status.

    It is an immutable class.

    Attributes
    ----------
    name : str
        The name of the port.
    io_direction : IO
        The I/O direction (INPUT, OUTPUT, INOUT).
    width : int
        The bit width of the port.
    side_of_tile : Side
        The side of the tile where the port is located.
    term : bool
        Indicates if the port is a termination port. Defaults to False.
    tile : 'Tile | None'
        The tile this port belongs to. Set once at construction and read-only
        thereafter. Defaults to None, leaving the port unattached.
    wire_direction : Direction
        The wire direction (for backward compatibility with legacy Port).
        Defaults to Direction.JUMP.
    source_name : str
        The source name of the wire connection. Defaults to "".
    x_offset : int
        The X-offset for wire routing. Defaults to 0.
    y_offset : int
        The Y-offset for wire routing. Defaults to 0.
    destination_name : str
        The destination name of the wire connection. Defaults to "".
    wire_count : int
        The number of wires. Defaults to 1.
    """

    name: str
    io_direction: IO
    width: int
    side_of_tile: Side
    term: bool = False
    tile: "Tile | None" = None
    # Backward compatibility fields for wire routing
    wire_direction: Direction = Direction.JUMP
    source_name: str = ""
    x_offset: int = 0
    y_offset: int = 0
    destination_name: str = ""
    wire_count: int = 1

    def __post_init__(self) -> None:
        """Validate base port fields after construction."""
        self._validate()

    def __repr__(self) -> str:
        """Return a string representation of the TilePort."""
        return (
            f"TilePort({{{self.side_of_tile}}} {self.io_direction.value} "
            f"{self.name}[{self.width - 1}:0])"
        )

    def serialize(self) -> dict:
        """Serialize the tile port to a dictionary."""
        return super().serialize() | {
            "side_of_tile": self.side_of_tile.value,
            "term": self.term,
            "tile": self.tile.name if self.tile is not None else None,
            "wire_direction": self.wire_direction.value,
            "source_name": self.source_name,
            "x_offset": self.x_offset,
            "y_offset": self.y_offset,
            "destination_name": self.destination_name,
            "wire_count": self.wire_count,
        }

    @property
    def routing_width(self) -> int:
        """Count the routing wires across all hops of this channel."""
        return (abs(self.x_offset) + abs(self.y_offset)) * self.wire_count

    @property
    def _null_terminated(self) -> bool:
        """Whether either end of this channel is NULL."""
        return NULL_PORT_NAME in (self.source_name, self.destination_name)

    @property
    def _auto_switch_matrix_width(self) -> int:
        """Wire width exposed to the switch matrix in AUTO mode."""
        if self._null_terminated and self.wire_direction != Direction.SJUMP:
            return self.routing_width
        return self.wire_count

    def get_port_regex(self, indexed: bool = False, prefix: str = "") -> str:
        """Match the port name or its indexed wires in flattened or bracket notation."""
        if self.routing_width == 1 and not self.name_is_null:
            return f"{prefix}{self.name}"
        if indexed:
            return rf"{prefix}{self.name}\[\d+\]"
        return rf"{prefix}{self.name}\d+"

    def expand_port_info_by_name(
        self, indexed: bool = False, prefix: str = "", escape: bool = False
    ) -> list[str]:
        """Expand the switch-matrix wires, including the full NULL-terminated span."""
        return self._expand_names(
            range(self._auto_switch_matrix_width),
            indexed=indexed,
            prefix=prefix,
            escape=escape,
        )

    def expand_port_info_by_name_top(
        self, indexed: bool = False, prefix: str = "", escape: bool = False
    ) -> list[str]:
        """Expand the final span of wires for a tile's top-level connection."""
        if self.wire_direction == Direction.SJUMP:
            indices = range(self.wire_count)
        elif self._null_terminated:
            indices = range(self.routing_width)
        else:
            indices = range(self.routing_width - self.wire_count, self.routing_width)
        return self._expand_names(
            indices, indexed=indexed, prefix=prefix, escape=escape
        )

    def _expand_names(
        self, indices: range, *, indexed: bool, prefix: str, escape: bool
    ) -> list[str]:
        """Format wire names for the given index range."""
        if self.name_is_null:
            return []
        name = prefix + self.name
        if not indexed:
            return [f"{name}{index}" for index in indices]
        if escape:
            return [rf"{name}\[{index}\]" for index in indices]
        return [f"{name}[{index}]" for index in indices]

    def expand_port_info(
        self, mode: ExpandMode = ExpandMode.SWITCH_MATRIX
    ) -> tuple[list[str], list[str]]:
        """Return source and destination wire names for the selected expansion mode."""
        start = 0
        match mode:
            case ExpandMode.SWITCH_MATRIX | ExpandMode.SWITCH_MATRIX_INDEXED:
                stop = self.wire_count
            case ExpandMode.AUTO_SWITCH_MATRIX | ExpandMode.AUTO_SWITCH_MATRIX_INDEXED:
                stop = self._auto_switch_matrix_width
            case ExpandMode.ALL | ExpandMode.ALL_INDEXED:
                stop = self.routing_width
            case ExpandMode.TOP | ExpandMode.TOP_INDEXED:
                stop = self.routing_width
                start = stop - self.wire_count
            case ExpandMode.AUTO_TOP | ExpandMode.AUTO_TOP_INDEXED:
                stop = self.routing_width
                if not self._null_terminated:
                    start = stop - self.wire_count
            case _:
                raise ValueError(f"Unknown port expansion mode {mode!r}.")

        if start == stop:
            stop = 1
        suffixes = [
            f"({index})" if mode.is_indexed else str(index)
            for index in range(start, stop)
        ]
        return (
            []
            if self.source_name == NULL_PORT_NAME
            else [self.source_name + suffix for suffix in suffixes],
            []
            if self.destination_name == NULL_PORT_NAME
            else [self.destination_name + suffix for suffix in suffixes],
        )


@dataclass(frozen=True, eq=False, repr=False)
class SlicedPort(Port):
    """A port that represents a slice of another port.

    The range is written `high downto low`, following VHDL: both endpoints are
    inclusive 0-based indices into the original port's own expansion, and `high`
    selects the most significant bit. `expand()` still lists bits least
    significant first, matching `Port.expand()`.

    Attributes
    ----------
    original_port : Port
        The original port being sliced.
    high : int
        The most significant bit index of the slice, inclusive.
    low : int
        The least significant bit index of the slice, inclusive.
    name : str
        Name inherited from `original_port`.
    io_direction : IO
        I/O direction inherited from `original_port`.
    width : int
        Bit width of the slice (`high - low + 1`).
    """

    original_port: Port
    high: int
    low: int
    name: str = field(init=False)
    io_direction: IO = field(init=False)
    width: int = field(init=False)

    def __post_init__(self) -> None:
        """Validate slice bounds and populate derived port attributes."""
        if self.low < 0:
            raise ValueError(f"Slice low index must not be negative, got {self.low}")
        if self.high < self.low:
            raise ValueError(
                f"Slice must be written high downto low, "
                f"got high={self.high} low={self.low}"
            )
        if self.high >= self.original_port.width:
            raise ValueError(
                f"Slice high index {self.high} is outside the width of "
                f"{self.original_port.name} ({self.original_port.width} bits)"
            )
        object.__setattr__(self, "name", self.original_port.name)
        object.__setattr__(self, "io_direction", self.original_port.io_direction)
        object.__setattr__(self, "width", self.high - self.low + 1)
        self._validate()

    def expand(self) -> list[str]:
        """Expand the slice into indexed wire names, least significant bit first."""
        low, high = self.low, self.high
        if isinstance(self.original_port, (BelPort, TilePort)):
            return [f"{self.original_port.name}[{i}]" for i in range(low, high + 1)]
        if isinstance(self.original_port, SlicedPort):
            # Index the parent's expansion relatively: the parent already carries
            # its own bit offset, so low..high select into that sub-list.
            parent_bits = self.original_port.expand()
            return [parent_bits[i] for i in range(low, high + 1)]
        raise ValueError(f"type {type(self.original_port)} not supported for slicing")

    def __repr__(self) -> str:
        """Return a string representation of the SlicedPort."""
        return (
            f"SlicedPort({self.io_direction.value} "
            f"{self.name}[{self.high}:{self.low}] "
            f"from {self.original_port.name})"
        )

    def serialize(self) -> dict:
        """Serialize the sliced port to a dictionary."""
        return super().serialize() | {
            "high": self.high,
            "low": self.low,
            "original_port": self.original_port.name,
        }


@dataclass(frozen=True, eq=False, repr=False)
class BelPort(Port):
    """A port on a BEL (Basic Element of Logic).

    Attributes
    ----------
    name : str
        The name of the port.
    io_direction : IO
        The I/O direction (INPUT, OUTPUT, INOUT).
    width : int
        The bit width of the port.
    prefix : str
        Prefix added to the port name. Defaults to "".
    external : bool
        Whether the port is exposed externally. Defaults to False.
    control : bool
        Whether the port is a control signal. Defaults to False.
    is_clock : bool
        Whether the port carries a clock. Defaults to False.
    is_global : bool
        Whether the port is driven by a fabric-wide signal. Defaults to False.
    net : str
        The net the port belongs to. Defaults to "", the global net.
    """

    name: str
    io_direction: IO
    width: int
    prefix: str = ""
    external: bool = False
    control: bool = False
    is_clock: bool = False
    is_global: bool = False
    net: str = ""

    def __post_init__(self) -> None:
        """Validate port fields and prepend any BEL prefix to the name."""
        self._validate()
        if self.prefix:
            object.__setattr__(self, "name", f"{self.prefix}{self.name}")

    @property
    def pin_name(self) -> str:
        """The name a user design connects: the port name without its prefix.

        The `UserCLK` port is called `CLK`.
        """
        name = self.name.removeprefix(self.prefix)
        return "CLK" if name == "UserCLK" else name

    @classmethod
    def free(cls, name: str, io_direction: IO) -> Self:
        """Return a one-bit port without a prefix that belongs to no BEL.

        Parameters
        ----------
        name : str
            The port name.
        io_direction : IO
            The port direction.

        Returns
        -------
        Self
            The port; a clock when `name` is `UserCLK`.
        """
        return cls(name, io_direction, 1, is_clock=name == "UserCLK")

    def serialize(self) -> dict:
        """Serialize the BEL port to a dictionary."""
        return super().serialize() | {
            "prefix": self.prefix,
            "external": self.external,
            "control": self.control,
        }


@dataclass(frozen=True, eq=False, repr=False)
class ConfigPort(Port):
    """A configuration port with features.

    Attributes
    ----------
    name : str
        The name of the port.
    io_direction : IO
        The I/O direction (INPUT, OUTPUT, INOUT).
    width : int
        The bit width of the port.
    features : list[FeatureValue]
        List of features associated with this port. Defaults to an empty list.
    feature_type : FeatureType
        The type of feature encoding. Defaults to FeatureType.ENUMERATE.
    """

    name: str
    io_direction: IO
    width: int
    features: list[FeatureValue] = field(default_factory=list)
    feature_type: FeatureType = FeatureType.ENUMERATE

    def __post_init__(self) -> None:
        """Validate port fields and normalize None features to an empty list."""
        self._validate()
        if self.features is None:
            object.__setattr__(self, "features", [])

    def __repr__(self) -> str:
        """Return a string representation of the ConfigPort."""
        return (
            f"ConfigPort({self.io_direction.value} "
            f"{self.name}[{self.width - 1}:0], features={self.features})"
        )

    def serialize(self) -> dict:
        """Serialize the config port to a dictionary."""
        return super().serialize() | {
            "features": self.features,
            "feature_type": self.feature_type.value,
        }


@dataclass(frozen=True, eq=False, repr=False)
class SharedPort(Port):
    """A port shared between multiple BELs.

    Attributes
    ----------
    name : str
        The name of the port.
    io_direction : IO
        The I/O direction (INPUT, OUTPUT, INOUT).
    width : int
        The bit width of the port.
    shared_with : str
        Name of the entity this port is shared with. Defaults to "".
    """

    name: str
    io_direction: IO
    width: int
    shared_with: str = ""

    def __post_init__(self) -> None:
        """Validate base port fields after construction."""
        self._validate()

    def share_expand(self) -> list[str]:
        """Expand the port name into a list of strings based on the width.

        Returns
        -------
        list[str]
            A list of expanded port names using the shared_with name.
        """
        return _expand_bus(self.shared_with, self.width)

    def serialize(self) -> dict:
        """Serialize the shared port to a dictionary."""
        return super().serialize() | {"shared_with": self.shared_with}
