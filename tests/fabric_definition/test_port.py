"""Unit tests for the Port class hierarchy introduced by the bel/port migration."""

from typing import Any, cast

import pytest

from fabulous.fabric_definition.define import (
    IO,
    FeatureType,
    FeatureValue,
    Side,
)
from fabulous.fabric_definition.port import (
    BelPort,
    ConfigPort,
    Port,
    SharedPort,
    SlicedPort,
    TilePort,
)


class TestPort:
    """Tests for the base Port class."""

    def test_zero_width_raises(self) -> None:
        """A non-positive width is rejected."""
        with pytest.raises(ValueError, match="Width must be greater than 0"):
            Port(name="A", io_direction=IO.INPUT, width=0)

    def test_bad_io_direction_raises(self) -> None:
        """A non-IO io_direction is rejected."""
        with pytest.raises(TypeError):
            Port(name="A", io_direction=cast("IO", "INPUT"), width=1)

    def test_non_string_name_raises(self) -> None:
        """A non-string name is rejected."""
        with pytest.raises(TypeError):
            Port(name=cast("str", 123), io_direction=IO.INPUT, width=1)

    @pytest.mark.parametrize(
        ("io_direction", "is_input", "is_output", "is_inout"),
        [
            (IO.INPUT, True, False, False),
            (IO.OUTPUT, False, True, False),
            (IO.INOUT, False, False, True),
        ],
    )
    def test_direction_predicates(
        self, io_direction: IO, is_input: bool, is_output: bool, is_inout: bool
    ) -> None:
        """Exactly one direction predicate holds for each IO direction."""
        port = Port(name="A", io_direction=io_direction, width=1)
        assert port.is_input is is_input
        assert port.is_output is is_output
        assert port.is_inout is is_inout

    @pytest.mark.parametrize(
        ("name", "expected"), [("NULL", True), ("N1BEG", False), ("null", False)]
    )
    def test_name_is_null(self, name: str, expected: bool) -> None:
        """Only the exact NULL placeholder name marks an unconnected wire end."""
        port = Port(name=name, io_direction=IO.INPUT, width=1)
        assert port.name_is_null is expected

    @pytest.mark.parametrize(
        ("width", "expected"), [(1, ["x"]), (3, ["x[0]", "x[1]", "x[2]"])]
    )
    def test_expand(self, width: int, expected: list[str]) -> None:
        """A width-1 port expands to its bare name, a wider one to indexed names."""
        assert Port(name="x", io_direction=IO.INPUT, width=width).expand() == expected

    def test_equality_is_identity(self) -> None:
        """Two distinct ports with equal data are not equal; identity holds."""
        p1 = Port(name="A", io_direction=IO.INPUT, width=1)
        p2 = Port(name="A", io_direction=IO.INPUT, width=1)
        assert p1 != p2
        assert p1 == p1
        assert hash(p1) == id(p1)

    def test_serialize(self) -> None:
        """Serialization contains name, io_direction value, width and net info."""
        port = Port(name="A", io_direction=IO.OUTPUT, width=2)
        assert port.serialize() == {
            "name": "A",
            "io_direction": IO.OUTPUT.value,
            "width": 2,
            "is_clock": False,
            "is_global": False,
            "net": "",
        }


class TestPortClockFields:
    """Tests for the clock and net metadata carried by every Port."""

    def test_user_clock_fields(self) -> None:
        """The global user clock is described by the base Port fields."""
        port = Port(
            name="UserCLK",
            io_direction=IO.INPUT,
            width=1,
            is_clock=True,
            is_global=True,
        )
        assert port.is_clock is True
        assert port.is_global is True
        assert port.net == ""

    @pytest.mark.parametrize("field", ["is_clock", "is_global"])
    def test_non_bool_flag_raises(self, field: str) -> None:
        """A non-bool clock flag is rejected."""
        bad_flag: dict[str, Any] = {field: "yes"}
        with pytest.raises(TypeError, match=f"{field} must be a bool"):
            Port(name="A", io_direction=IO.INPUT, width=1, **bad_flag)

    def test_serialize_includes_clock_fields(self) -> None:
        """Serialization carries is_clock, is_global and net."""
        port = Port(
            name="clk_fast",
            io_direction=IO.INPUT,
            width=1,
            is_clock=True,
            net="fast",
        )
        assert port.serialize() == {
            "name": "clk_fast",
            "io_direction": IO.INPUT.value,
            "width": 1,
            "is_clock": True,
            "is_global": False,
            "net": "fast",
        }


class TestBelPort:
    """Tests for BelPort."""

    @pytest.mark.parametrize(
        ("name", "pin_name"),
        [("LA_I0", "I0"), ("LA_UserCLK", "CLK")],
        ids=["data", "clock"],
    )
    def test_pin_name_drops_prefix(self, name: str, pin_name: str) -> None:
        """The pin name drops the prefix, and `UserCLK` is called `CLK`."""
        port = BelPort(name=name, io_direction=IO.INPUT, width=1, prefix="LA_")
        assert port.pin_name == pin_name

    def test_free_port_belongs_to_no_bel(self) -> None:
        """A free port has no prefix, one bit, and is a clock only for `UserCLK`."""
        data, clock = BelPort.free("O", IO.OUTPUT), BelPort.free("UserCLK", IO.INPUT)
        assert (data.name, data.width, data.is_clock) == ("O", 1, False)
        assert (clock.name, clock.width, clock.is_clock) == ("UserCLK", 1, True)

    def test_name_without_the_prefix_raises(self) -> None:
        """The name must already start with the BEL prefix."""
        with pytest.raises(ValueError, match="does not start with prefix LA_"):
            BelPort(name="I0", io_direction=IO.INPUT, width=1, prefix="LA_")

    def test_expand_uses_prefixed_name(self) -> None:
        """Expansion uses the prefixed name."""
        port = BelPort(name="lut_sig", io_direction=IO.INPUT, width=1, prefix="lut_")
        assert port.expand() == ["lut_sig"]

    def test_clock_fields_reach_the_base_port(self) -> None:
        """Clock metadata passed to a BelPort is stored on the base Port."""
        port = BelPort(
            name="UserCLK",
            io_direction=IO.INPUT,
            width=1,
            is_clock=True,
            net="UserCLK",
        )
        assert port.is_clock is True
        assert port.is_global is False
        assert port.net == "UserCLK"

    def test_serialize_includes_belport_fields(self) -> None:
        """Serialization adds prefix, external and control."""
        port = BelPort(name="lut_sig", io_direction=IO.INPUT, width=1, prefix="lut_")
        data = port.serialize()
        assert data["name"] == "lut_sig"
        assert data["prefix"] == "lut_"
        assert data["external"] is False
        assert data["control"] is False


class TestConfigPort:
    """Tests for ConfigPort."""

    def test_defaults(self) -> None:
        """Features default to empty and feature_type to ENUMERATE."""
        port = ConfigPort(name="cfg", io_direction=IO.INPUT, width=8)
        assert port.features == []
        assert port.feature_type == FeatureType.ENUMERATE

    def test_custom_features(self) -> None:
        """Custom features are stored as given."""
        features = [FeatureValue("INIT", 0), FeatureValue("MODE", None)]
        port = ConfigPort(
            name="cfg",
            io_direction=IO.INPUT,
            width=2,
            features=features,
        )
        assert port.features == features


class TestSlicedPort:
    """Tests for SlicedPort's inclusive high/low bit range."""

    def test_width_spans_high_to_low_inclusive(self) -> None:
        """The slice width counts both endpoints."""
        original = BelPort(name="bus", io_direction=IO.OUTPUT, width=8)
        assert SlicedPort.of(original, high=5, low=2).width == 4
        assert SlicedPort.of(original, high=3, low=3).width == 1

    def test_expand_indexes_the_original_port(self) -> None:
        """Expansion names the original port's bits from low up to high."""
        original = BelPort(name="bus", io_direction=IO.OUTPUT, width=8)
        assert SlicedPort.of(original, high=3, low=1).expand() == [
            "bus[1]",
            "bus[2]",
            "bus[3]",
        ]

    def test_expand_of_nested_slice_indexes_the_parent(self) -> None:
        """A slice of a slice selects into the parent's expansion."""
        original = BelPort(name="bus", io_direction=IO.OUTPUT, width=8)
        parent = SlicedPort.of(original, high=5, low=2)
        assert SlicedPort.of(parent, high=2, low=1).expand() == ["bus[3]", "bus[4]"]

    def test_serialize_carries_high_and_low(self) -> None:
        """Serialization records the endpoints separately."""
        original = BelPort(name="bus", io_direction=IO.OUTPUT, width=8)
        data = SlicedPort.of(original, high=6, low=4).serialize()
        assert data["high"] == 6
        assert data["low"] == 4
        assert data["original_port"] == "bus"

    @pytest.mark.parametrize(
        ("high", "low", "match"),
        [
            (3, -1, "must not be negative"),
            (2, 5, "high downto low"),
            (8, 0, "outside the width"),
            (-1, -1, "must not be negative"),
        ],
    )
    def test_invalid_range_raises(self, high: int, low: int, match: str) -> None:
        """A slice outside the original port or written low-to-high is rejected."""
        original = BelPort(name="bus", io_direction=IO.OUTPUT, width=8)
        with pytest.raises(ValueError, match=match):
            SlicedPort.of(original, high=high, low=low)

    def test_endpoints_are_required(self) -> None:
        """The range must be given explicitly; there is no default slice."""
        original = BelPort(name="bus", io_direction=IO.OUTPUT, width=8)
        with pytest.raises(TypeError):
            SlicedPort.of(original)  # ty: ignore[missing-argument]


class TestSharedPort:
    """Tests for SharedPort."""

    @pytest.mark.parametrize(
        ("width", "expected"),
        [(1, ["shared"]), (3, ["shared[0]", "shared[1]", "shared[2]"])],
    )
    def test_share_expand(self, width: int, expected: list[str]) -> None:
        """Expansion uses the shared_with name, indexed when wider than one bit."""
        port = SharedPort(
            name="bus", io_direction=IO.INPUT, width=width, shared_with="shared"
        )
        assert port.share_expand() == expected


class TestTilePort:
    """Tests for TilePort ordering and construction."""

    def test_tile_back_reference_defaults_to_none(self) -> None:
        """An unattached port has no owning tile."""
        port = TilePort(
            name="n", io_direction=IO.OUTPUT, width=1, side_of_tile=Side.NORTH
        )
        assert port.tile is None
