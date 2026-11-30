"""Wire class for managing connections between tiles."""

import re
from dataclasses import dataclass, field

from fabulous.fabric_definition.define import Direction
from fabulous.fabric_definition.timing import Ns


@dataclass(frozen=True, slots=True)
class WirePip:
    """A tile wire from `src` in this tile to `dst` in the tile at its offset.

    Attributes
    ----------
    src : str
        Wire source in this tile.
    dst : str
        Wire destination in the tile at the wire offset.
    """

    src: str
    dst: str


@dataclass(frozen=True, eq=True)
class Wire:
    """Store wire connections that span across multiple tiles.

    If working on connections between two adjacent tiles,
    the Port class should have all the required information.
    The main use of this class is to assist model generation,
    where information at individual wire level is needed.

    Attributes
    ----------
    direction : Direction
        The direction of the wire
    source : str
        The source name of the wire
    x_offset : int
        The X-offset of the wire
    y_offset : int
        The Y-offset of the wire
    destination : str
        The destination name of the wire
    source_tile : str
        The source tile name of the wire
    destination_tile : str
        The destination tile name of the wire
    delay : Ns | None
        Delay of the wire, set by the placeholder timing or by characterisation
        through `dataclasses.replace`. None until one of them ran. Not part of
        equality or the hash, which de-duplicates a tile's wires.
    """

    direction: Direction
    source: str
    x_offset: int
    y_offset: int
    destination: str
    source_tile: str
    destination_tile: str
    delay: Ns | None = field(default=None, compare=False)

    @property
    def pip(self) -> WirePip:
        """The pip of the wire, which keys its delay.

        Returns
        -------
        WirePip
            The pip from `source` to `destination`.
        """
        return WirePip(src=self.source, dst=self.destination)

    def get_delay(self) -> Ns:
        """Return the delay of the wire.

        Returns
        -------
        Ns
            The wire delay.

        Raises
        ------
        ValueError
            If no timing is set on the wire.
        """
        if self.delay is None:
            raise ValueError(f"Wire {self} of tile {self.source_tile!r} has no delay.")
        return self.delay

    def __repr__(self) -> str:
        """Return string representation of the wire.

        Returns
        -------
        str
            A compact string showing source, offsets, and destination.
        """
        return f"{self.source}-X{self.x_offset}Y{self.y_offset}>{self.destination}"

    def __eq__(self, __o: object, /) -> bool:
        """Check if two `Wire` objects are equal.

        Two wires are considered equal if they have the same
        source and destination names.

        Parameters
        ----------
        __o : object
            The object to compare with.

        Returns
        -------
        bool
            True if the wires are equal, False otherwise.
        """
        if __o is None or not isinstance(__o, Wire):
            return False
        return self.source == __o.source and self.destination == __o.destination

    def __post_init__(self) -> None:
        """Validate wire configuration after initialization.

        Check that source and destination tile names follow the expected format
        (X{num}Y{num}) or are empty for boundary conditions. This validation
        ensures that wires don't reference tiles outside the fabric boundaries.

        Raises
        ------
        ValueError
            If source or destination tile names are invalid for non-zero offsets.
        """

        def valid_source_destination(name: str) -> bool:
            """Check if the source or destination tile name is valid."""
            if self.x_offset == 0 and self.y_offset == 0:
                return True
            if not name:
                return True
            return re.match(r"^X\d+Y\d+$", name) is not None

        if not valid_source_destination(self.source_tile):
            raise ValueError(
                f"Invalid source tile name: {self.source_tile} for wire {self}, "
                "your source is located out side of the fabric, please check the "
                "source and destination port offset."
            )
        if not valid_source_destination(self.destination_tile):
            raise ValueError(
                f"Invalid destination tile name: {self.destination_tile} for wire "
                f"{self}, "
                "your destination is located out side of the fabric, please check "
                "the source and destination port offset."
            )
