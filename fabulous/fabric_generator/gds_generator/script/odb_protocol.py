"""Protocols for ODB objects used in FABulous."""

# ruff: noqa: D102

from typing import Any, Protocol


class OdbReaderLike(Protocol):
    """Protocol describing the reader object provided by the click wrapper."""

    dbunits: float
    tech: Any
    block: Any
    name: str


class odbBTermLike(Protocol):
    """Protocol describing the odb.dbBTerm object."""

    def getName(self) -> str: ...
    def getBPins(self) -> list[Any]: ...
    def setIoType(self, io_type: str) -> None: ...
    def setSigType(self, sig_type: str) -> None: ...
    def setSpecial(self) -> None: ...


class odbPointLike(Protocol):
    """Protocol describing the odb.dbPoint object."""

    def x(self) -> int: ...
    def y(self) -> int: ...


class odbRectLike(Protocol):
    """Protocol describing the odb.dbRect object."""

    def xMin(self) -> int: ...
    def yMin(self) -> int: ...
    def xMax(self) -> int: ...
    def yMax(self) -> int: ...
    def dx(self) -> int: ...
    def dy(self) -> int: ...
    def xCenter(self) -> int: ...
    def yCenter(self) -> int: ...
    def ll(self) -> odbPointLike: ...
    def ul(self) -> odbPointLike: ...
    def ur(self) -> odbPointLike: ...
    def lr(self) -> odbPointLike: ...
    def center(self) -> odbPointLike: ...


class OdbNetLike(Protocol):
    """Protocol describing the odb.dbNet object."""

    def getName(self) -> str: ...
    def getSigType(self) -> str: ...
    def setSigType(self, sig_type: str) -> None: ...
    def setSpecial(self) -> None: ...


class OdbBlockLike(Protocol):
    """Protocol describing the odb.dbBlock object."""

    def findNet(self, name: str) -> OdbNetLike | None: ...


class OdbSWireLike(Protocol):
    """Protocol describing the odb.dbSWire object."""

    def getNet(self) -> OdbNetLike: ...


class OdbBPinLike(Protocol):
    """Protocol describing the odb.dbBPin object."""

    def setPlacementStatus(self, status: str) -> None: ...


class OdbNetFactoryLike(Protocol):
    """Protocol describing the odb.dbNet class and its create method."""

    def create(self, block: OdbBlockLike, name: str) -> OdbNetLike: ...


class OdbSWireFactoryLike(Protocol):
    """Protocol describing the odb.dbSWire class and its create method."""

    def create(self, net: OdbNetLike, wire_type: str) -> OdbSWireLike: ...


class OdbBTermFactoryLike(Protocol):
    """Protocol describing the odb.dbBTerm class and its create method."""

    def create(self, net: OdbNetLike, name: str) -> odbBTermLike: ...


class OdbModuleLike(Protocol):
    """Protocol describing the odb module members that create power nets and pins."""

    @property
    def dbNet(self) -> OdbNetFactoryLike: ...
    @property
    def dbSWire(self) -> OdbSWireFactoryLike: ...
    @property
    def dbBTerm(self) -> OdbBTermFactoryLike: ...

    def dbBPin_create(self, bterm: odbBTermLike) -> OdbBPinLike: ...
    def dbSBox_create(
        self,
        swire: OdbSWireLike,
        layer: object,
        x1: int,
        y1: int,
        x2: int,
        y2: int,
        wire_shape_type: str,
    ) -> object: ...
    def dbBox_create(
        self,
        bpin: OdbBPinLike,
        layer: object,
        x1: int,
        y1: int,
        x2: int,
        y2: int,
    ) -> object: ...
