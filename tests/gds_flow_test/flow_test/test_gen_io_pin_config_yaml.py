"""Tests for gen_io_pin_config_yaml module - IO pin configuration generation.

Tests focus on:
- PinOrderConfig dataclass
- Tile port serialization
- SuperTile port serialization
- IO pin configuration generation
"""

from pathlib import Path
from typing import cast
from unittest.mock import MagicMock

import pytest
import yaml
from pytest_mock import MockerFixture

from fabulous.custom_exception import StaleIOPinConfigError
from fabulous.fabric_definition.define import IO, PinOrderConfig, PinSortMode, Side
from fabulous.fabric_definition.fabric import Fabric
from fabulous.fabric_definition.port import BelPort
from fabulous.fabric_definition.supertile import SuperTile
from fabulous.fabric_definition.tile import Tile
from fabulous.fabric_generator.gds_generator.gen_io_pin_config_yaml import (
    _serialize_supertile_ports,
    _serialize_tile_ports,
    generate_IO_pin_order_config,
)
from fabulous.fabric_generator.parser.parse_csv import parse_port_line
from tests.conftest import make_empty_tile, make_fabric_from_grid


class TestPinOrderConfig:
    """Tests for PinOrderConfig dataclass."""

    def test_default_initialization(self) -> None:
        """Test PinOrderConfig default values."""
        config = PinOrderConfig()

        assert config.min_distance is None
        assert config.max_distance is None
        assert config.pins == []
        assert config.sort_mode == PinSortMode.BUS_MAJOR
        assert config.reverse_result is False

    def test_custom_initialization(self) -> None:
        """Test PinOrderConfig with custom values."""
        config = PinOrderConfig(
            min_distance=10,
            max_distance=100,
            pins=["pin1", "pin2"],
            sort_mode=PinSortMode.BIT_MINOR,
            reverse_result=True,
        )

        assert config.min_distance == 10
        assert config.max_distance == 100
        assert config.pins == ["pin1", "pin2"]
        assert config.sort_mode == PinSortMode.BIT_MINOR
        assert config.reverse_result is True

    def test_call_binds_pins(self) -> None:
        """Test that __call__ binds pins to the config."""
        config = PinOrderConfig(min_distance=5)
        result = config(["a", "b", "c"])

        assert result is config
        assert config.pins == ["a", "b", "c"]

    def test_call_returns_self(self) -> None:
        """Test that __call__ returns self for chaining."""
        config = PinOrderConfig()
        result = config(["pin"])

        assert result is config

    def test_to_dict_basic(self) -> None:
        """Test to_dict serialization with basic values."""
        config = PinOrderConfig()
        config(["pin1", "pin2"])

        result = config.to_dict()

        assert result["min_distance"] is None
        assert result["max_distance"] is None
        assert result["pins"] == ["pin1", "pin2"]
        assert result["sort_mode"] == str(PinSortMode.BUS_MAJOR)
        assert result["reverse_result"] is False

    def test_to_dict_with_custom_values(self) -> None:
        """Test to_dict serialization with custom values."""
        config = PinOrderConfig(
            min_distance=5,
            max_distance=50,
            sort_mode=PinSortMode.BIT_MINOR,
            reverse_result=True,
        )
        config(["a", "b"])

        result = config.to_dict()

        assert result["min_distance"] == 5
        assert result["max_distance"] == 50
        assert result["pins"] == ["a", "b"]
        assert result["reverse_result"] is True

    def test_to_dict_empty_pins(self) -> None:
        """Test to_dict with no pins bound."""
        config = PinOrderConfig()
        result = config.to_dict()

        assert result["pins"] == []

    def test_to_dict_integer_pins(self) -> None:
        """Test to_dict with integer pin values."""
        config = PinOrderConfig()
        config([1, 2, 3])

        result = config.to_dict()

        assert result["pins"] == [1, 2, 3]


class TestSerializeTilePorts:
    """Tests for _serialize_tile_ports function."""

    @pytest.fixture
    def mock_tile(self, mocker: MockerFixture) -> Tile:
        """Create a mock tile for testing."""
        tile = mocker.MagicMock(spec=Tile)

        # Mock ports
        north_port = mocker.MagicMock()
        north_port.get_port_regex.return_value = r"N\[\d+\]"

        east_port = mocker.MagicMock()
        east_port.get_port_regex.return_value = r"E\[\d+\]"

        south_port = mocker.MagicMock()
        south_port.get_port_regex.return_value = r"S\[\d+\]"

        west_port = mocker.MagicMock()
        west_port.get_port_regex.return_value = r"W\[\d+\]"

        # Set up side port methods
        tile.getNorthSidePorts.return_value = [north_port]
        tile.getEastSidePorts.return_value = [east_port]
        tile.getSouthSidePorts.return_value = [south_port]
        tile.getWestSidePorts.return_value = [west_port]

        # Pin order config for each side
        tile.pinOrderConfig = {
            Side.NORTH: PinOrderConfig(),
            Side.EAST: PinOrderConfig(),
            Side.SOUTH: PinOrderConfig(),
            Side.WEST: PinOrderConfig(),
        }

        # No BELs
        tile.bels = []

        return tile

    def test_serialize_tile_ports_basic(self, mock_tile: Tile) -> None:
        """Test basic tile port serialization."""
        result = _serialize_tile_ports(mock_tile)

        # Should have all four sides
        assert "NORTH" in result
        assert "EAST" in result
        assert "SOUTH" in result
        assert "WEST" in result

    def test_serialize_tile_ports_north_includes_clock_and_strobe(
        self, mock_tile: Tile
    ) -> None:
        """Test that north side includes UserCLKo and FrameStrobe_O."""
        result = _serialize_tile_ports(mock_tile)

        # North should have port + UserCLKo + FrameStrobe_O
        assert len(result["NORTH"]) >= 3

        # Check for expected pins in the config
        pin_lists = [config["pins"] for config in result["NORTH"]]
        all_pins = [pin for pins in pin_lists for pin in pins]

        assert "UserCLKo" in all_pins or any("UserCLKo" in str(p) for p in all_pins)

    def test_serialize_tile_ports_south_includes_clock_and_strobe(
        self, mock_tile: Tile
    ) -> None:
        """Test that south side includes UserCLK and FrameStrobe."""
        result = _serialize_tile_ports(mock_tile)

        # South should have port + UserCLK + FrameStrobe
        assert len(result["SOUTH"]) >= 3

        pin_lists = [config["pins"] for config in result["SOUTH"]]
        all_pins = [pin for pins in pin_lists for pin in pins]

        assert "UserCLK" in all_pins or any("UserCLK" in str(p) for p in all_pins)

    def test_serialize_tile_ports_user_clk_side_west(self, mock_tile: Tile) -> None:
        """With a W2E clock, UserCLK sits on WEST and UserCLKo on EAST."""
        result = _serialize_tile_ports(mock_tile, user_clk_side=Side.WEST)

        def pins(side: str) -> list[str]:
            return [p for config in result[side] for p in config["pins"]]

        assert "UserCLK" in pins("WEST")
        assert "UserCLKo" in pins("EAST")
        assert not any("UserCLK" in p for p in pins("NORTH") + pins("SOUTH"))

    def test_serialize_tile_ports_east_includes_frame_data_o(
        self, mock_tile: Tile
    ) -> None:
        """Test that east side includes FrameData_O."""
        result = _serialize_tile_ports(mock_tile)

        # East should have port + FrameData_O
        assert len(result["EAST"]) >= 2

    def test_serialize_tile_ports_west_includes_frame_data(
        self, mock_tile: Tile
    ) -> None:
        """Test that west side includes FrameData."""
        result = _serialize_tile_ports(mock_tile)

        # West should have port + FrameData
        assert len(result["WEST"]) >= 2

    def test_serialize_tile_ports_with_prefix(self, mock_tile: Tile) -> None:
        """Test serialization with a prefix."""
        result = _serialize_tile_ports(mock_tile, prefix="Tile_X0Y0_")

        # Verify prefix is applied
        pin_lists = [config["pins"] for config in result["NORTH"]]
        all_pins = [pin for pins in pin_lists for pin in pins]

        assert any("Tile_X0Y0_" in str(p) for p in all_pins)

    def test_serialize_tile_ports_with_bels(self, mocker: MockerFixture) -> None:
        """Test serialization with BEL external ports."""
        tile = mocker.MagicMock()

        # Empty side ports
        tile.getNorthSidePorts.return_value = []
        tile.getEastSidePorts.return_value = []
        tile.getSouthSidePorts.return_value = []
        tile.getWestSidePorts.return_value = []

        tile.pinOrderConfig = {
            Side.NORTH: PinOrderConfig(),
            Side.EAST: PinOrderConfig(),
            Side.SOUTH: PinOrderConfig(),
            Side.WEST: PinOrderConfig(),
        }

        # BEL with external ports
        bel = mocker.MagicMock()
        bel.external_input_ports = [BelPort("ext_in", IO.INPUT, 1, external=True)]
        bel.external_output_ports = [BelPort("ext_out", IO.OUTPUT, 1, external=True)]
        tile.bels = [bel]

        result = _serialize_tile_ports(tile, external_port_side=Side.SOUTH)

        # Check that BEL ports are on the south side
        south_configs = result["SOUTH"]
        pin_lists = [config["pins"] for config in south_configs]
        all_pins = [pin for pins in pin_lists for pin in pins]

        assert "ext_in" in all_pins
        assert "ext_out" in all_pins

    def test_serialize_tile_ports_empty_port_regex(self, mock_tile: Tile) -> None:
        """Test handling of ports that return empty regex."""
        # Make one port return empty regex
        north_ports = cast("MagicMock", mock_tile.getNorthSidePorts)
        north_ports.return_value[0].get_port_regex.return_value = ""

        result = _serialize_tile_ports(mock_tile)

        # Should still work without errors
        assert "NORTH" in result


class TestSerializeSupertilePorts:
    """Tests for _serialize_supertile_ports function."""

    @pytest.fixture
    def mock_supertile(self, mocker: MockerFixture) -> SuperTile:
        """Create a mock supertile for testing."""
        supertile = mocker.MagicMock(spec=SuperTile)
        supertile.bels = []

        # Create a mock tile for the tilemap
        mock_tile = mocker.MagicMock()
        mock_tile.pinOrderConfig = {
            Side.NORTH: PinOrderConfig(),
            Side.EAST: PinOrderConfig(),
            Side.SOUTH: PinOrderConfig(),
            Side.WEST: PinOrderConfig(),
        }
        mock_tile.bels = []

        # 2x2 supertile
        supertile.tileMap = [
            [mock_tile, mock_tile],
            [mock_tile, mock_tile],
        ]

        # Mock port with side information
        north_port = mocker.MagicMock()
        north_port.side_of_tile = Side.NORTH
        north_port.get_port_regex.return_value = r"N\[\d+\]"

        south_port = mocker.MagicMock()
        south_port.side_of_tile = Side.SOUTH
        south_port.get_port_regex.return_value = r"S\[\d+\]"

        # Return ports around tile
        supertile.get_ports_around_tile.return_value = {
            "0,0": [[south_port]],
            "1,1": [[north_port]],
        }

        return supertile

    def test_serialize_supertile_ports_basic(self, mock_supertile: SuperTile) -> None:
        """Test basic supertile port serialization."""
        result = _serialize_supertile_ports(mock_supertile, external_port_sides={})

        # Should have keys for tiles with ports
        assert "X0Y0" in result or "X1Y1" in result

    def test_serialize_supertile_ports_empty_port_lists(
        self, mocker: MockerFixture
    ) -> None:
        """Test handling of empty port lists."""
        supertile = mocker.MagicMock()
        supertile.bels = []
        supertile.get_ports_around_tile.return_value = {}

        result = _serialize_supertile_ports(supertile, external_port_sides={})

        assert result == {}

    def test_serialize_supertile_ports_with_prefix(
        self, mock_supertile: SuperTile
    ) -> None:
        """Test supertile serialization with prefix."""
        result = _serialize_supertile_ports(
            mock_supertile, prefix="Test_", external_port_sides={}
        )

        # Result should contain tile coordinates
        assert isinstance(result, dict)

    def test_frame_signals_on_perimeter_sides_without_routing_ports(
        self, mocker: MockerFixture
    ) -> None:
        """Frame-chain signals must appear on every perimeter side even when that
        side carries no routing wires.

        Regression: W2_IO is a 1-wide 2-tall supertile where NORTH/WEST of the
        top tile and SOUTH/WEST of the bottom tile have no routing ports.  The
        old code only emitted frame signals inside the routing-port loop, so
        those sides were silently omitted from the YAML, causing the GDS flow
        to fail with "not found in config but found in design" errors.
        """
        supertile = mocker.MagicMock(spec=SuperTile)
        supertile.bels = []

        def _tile() -> Tile:
            t = mocker.MagicMock()
            t.pinOrderConfig = {s: PinOrderConfig() for s in Side}
            return t

        tile_top = _tile()
        tile_bot = _tile()
        # 1-wide, 2-tall layout — tile_top above tile_bot
        supertile.tileMap = [[tile_top], [tile_bot]]

        # tile_top (0,0): only EAST has routing ports; NORTH and WEST do not
        east_port_top = mocker.MagicMock()
        east_port_top.side_of_tile = Side.EAST
        east_port_top.get_port_regex.return_value = r"Tile_X0Y0_E1BEG\[\d+\]"

        # tile_bot (0,1): only EAST has routing ports; SOUTH and WEST do not
        east_port_bot = mocker.MagicMock()
        east_port_bot.side_of_tile = Side.EAST
        east_port_bot.get_port_regex.return_value = r"Tile_X0Y1_E1BEG\[\d+\]"

        # get_ports_around_tile() mirrors the real function:
        #   tile_top (0,0) perimeter: NORTH, EAST, WEST  (SOUTH is interior)
        #   tile_bot (0,1) perimeter: EAST, SOUTH, WEST  (NORTH is interior)
        # Empty lists represent perimeter sides with no routing ports.
        supertile.get_ports_around_tile.return_value = {
            "0,0": [[], [east_port_top], []],  # NORTH=[], EAST=[port], WEST=[]
            "0,1": [[east_port_bot], [], []],  # EAST=[port], SOUTH=[], WEST=[]
        }

        result = _serialize_supertile_ports(supertile, external_port_sides={})

        def pins_for(tile_key: str, side: str) -> list[str]:
            return [p for entry in result[tile_key][side] for p in entry["pins"]]

        # ── tile_top (X0Y0) ──────────────────────────────────────────────────
        # EAST: routing port present + FrameData_O
        east_top = pins_for("X0Y0", "EAST")
        assert any(r"E1BEG" in p for p in east_top), "routing port missing from EAST"
        assert any("FrameData_O" in p for p in east_top), (
            "FrameData_O missing from EAST"
        )

        # NORTH: no routing port, but FrameStrobe_O must still be present
        north_top = pins_for("X0Y0", "NORTH")
        assert any("FrameStrobe_O" in p for p in north_top), (
            "FrameStrobe_O missing from NORTH of top tile (no routing ports there)"
        )

        # WEST: no routing port, but FrameData must still be present
        west_top = pins_for("X0Y0", "WEST")
        assert any("FrameData" in p and "FrameData_O" not in p for p in west_top), (
            "FrameData missing from WEST of top tile (no routing ports there)"
        )

        # ── tile_bot (X0Y1) ──────────────────────────────────────────────────
        east_bot = pins_for("X0Y1", "EAST")
        assert any("FrameData_O" in p for p in east_bot), (
            "FrameData_O missing from EAST"
        )

        # SOUTH: no routing port, but FrameStrobe must still be present
        south_bot = pins_for("X0Y1", "SOUTH")
        assert any(
            "FrameStrobe" in p and "FrameStrobe_O" not in p for p in south_bot
        ), "FrameStrobe missing from SOUTH of bottom tile (no routing ports there)"

        # WEST: no routing port, but FrameData must still be present
        west_bot = pins_for("X0Y1", "WEST")
        assert any("FrameData" in p and "FrameData_O" not in p for p in west_bot), (
            "FrameData missing from WEST of bottom tile (no routing ports there)"
        )

        # ── interior sides must not carry frame signals ───────────────────────
        # tile_top SOUTH and tile_bot NORTH are shared interior sides
        south_top = pins_for("X0Y0", "SOUTH")
        assert not any("Frame" in p for p in south_top), (
            "interior SOUTH of top tile must not have frame signals"
        )
        north_bot = pins_for("X0Y1", "NORTH")
        assert not any("Frame" in p for p in north_bot), (
            "interior NORTH of bottom tile must not have frame signals"
        )

    @pytest.mark.parametrize(
        ("bel_on_subtile", "match"),
        [
            pytest.param(True, r"Subtile X0Y0 .*\['sub_ext'\]", id="subtile_bel"),
            pytest.param(False, r"Master subtile X0Y0 .*\['st_ext'\]", id="st_bel"),
        ],
    )
    def test_external_bel_pins_without_perimeter_side_raise(
        self, mocker: MockerFixture, bel_on_subtile: bool, match: str
    ) -> None:
        """External BEL pins on a subtile with no perimeter side are rejected."""

        def bel_with_external_pin(pin_name: str) -> MagicMock:
            pin = mocker.MagicMock()
            pin.name = pin_name
            bel = mocker.MagicMock()
            bel.external_input_ports = [pin]
            bel.external_output_ports = []
            return bel

        interior_tile = mocker.MagicMock()
        interior_tile.bels = (
            [bel_with_external_pin("sub_ext")] if bel_on_subtile else []
        )
        supertile = mocker.MagicMock()
        supertile.bels = [] if bel_on_subtile else [bel_with_external_pin("st_ext")]
        supertile.tileMap = [[interior_tile]]
        supertile.get_master_tile_coords.return_value = (0, 0)
        supertile.get_ports_around_tile.return_value = {"0,0": []}

        with pytest.raises(ValueError, match=match):
            _serialize_supertile_ports(supertile, external_port_sides={})

    def test_serialize_supertile_ports_none_tile(self, mocker: MockerFixture) -> None:
        """A port entry for a `None` sub-tile violates the supertile invariant."""
        supertile = mocker.MagicMock()
        supertile.bels = []

        # TileMap with None
        supertile.tileMap = [[None]]

        port = mocker.MagicMock()
        port.side_of_tile = Side.SOUTH
        port.get_port_regex.return_value = r"S\[\d+\]"

        supertile.get_ports_around_tile.return_value = {
            "0,0": [[port]],
        }

        with pytest.raises(AssertionError):
            _serialize_supertile_ports(supertile, external_port_sides={})


class TestGenerateIOPinOrderConfig:
    """Tests for generate_IO_pin_order_config function."""

    @pytest.fixture
    def mock_fabric(self, mocker: MockerFixture) -> Fabric:
        """Create a mock fabric for testing."""
        fabric = mocker.MagicMock(spec=Fabric)
        fabric.commonWirePair = []
        fabric.find_tile_positions.return_value = [(0, 0)]
        fabric.determine_border_side.return_value = Side.SOUTH
        return fabric

    @pytest.fixture
    def mock_tile(self, mocker: MockerFixture) -> Tile:
        """Create a mock tile for testing."""
        tile = mocker.MagicMock(spec=Tile)

        # Empty side ports for simplicity
        tile.getNorthSidePorts.return_value = []
        tile.getEastSidePorts.return_value = []
        tile.getSouthSidePorts.return_value = []
        tile.getWestSidePorts.return_value = []

        tile.pinOrderConfig = {
            Side.NORTH: PinOrderConfig(),
            Side.EAST: PinOrderConfig(),
            Side.SOUTH: PinOrderConfig(),
            Side.WEST: PinOrderConfig(),
        }

        tile.bels = []

        return tile

    def test_generate_io_pin_order_config_writes_yaml(
        self, mock_tile: Tile, tmp_path: Path
    ) -> None:
        """Test that config is written to YAML file."""
        outfile = tmp_path / "test_config.yaml"

        generate_IO_pin_order_config(mock_tile, outfile)

        assert outfile.exists()

        # Verify YAML can be loaded
        with outfile.open() as f:
            config = yaml.safe_load(f)

        assert "X0Y0" in config

    @pytest.mark.parametrize(
        ("user_edit", "fabric_changed", "expect_kept"),
        [
            pytest.param(False, True, False, id="untouched-regenerated"),
            pytest.param(True, False, True, id="edited-kept"),
        ],
    )
    def test_generate_io_pin_order_config_existing_file(
        self,
        mock_tile: Tile,
        mock_fabric: Fabric,
        tmp_path: Path,
        user_edit: bool,
        fabric_changed: bool,
        expect_kept: bool,
    ) -> None:
        """Test which existing files are regenerated and which are kept."""
        outfile = tmp_path / "io_pin_order.yaml"
        mock_fabric.userCLKSide = Side.SOUTH
        generate_IO_pin_order_config(mock_tile, outfile, fabric=mock_fabric)
        if user_edit:
            outfile.write_text(
                outfile.read_text().replace(
                    "reverse_result: false", "reverse_result: true", 1
                )
            )
        existing = outfile.read_text()

        if fabric_changed:
            mock_fabric.userCLKSide = Side.WEST
        generate_IO_pin_order_config(mock_tile, outfile, fabric=mock_fabric)

        assert (outfile.read_text() == existing) == expect_kept

    def test_generate_io_pin_order_config_stamps_file_without_hash(
        self, mock_tile: Tile, mock_fabric: Fabric, tmp_path: Path
    ) -> None:
        """Test that a file without the hash key keeps its body and gains the key."""
        outfile = tmp_path / "io_pin_order.yaml"
        generate_IO_pin_order_config(mock_tile, outfile, fabric=mock_fabric)
        generated = outfile.read_text()
        hash_line, _, body = generated.partition("\n")
        hand_written = "# hand-written\n" + body.replace(
            "reverse_result: false", "reverse_result: true", 1
        )
        outfile.write_text(hand_written)

        generate_IO_pin_order_config(mock_tile, outfile, fabric=mock_fabric)

        assert outfile.read_text() == f"{hash_line}\n{hand_written}"

    def test_generate_io_pin_order_config_unstampable_file_raises(
        self, mock_tile: Tile, mock_fabric: Fabric, tmp_path: Path
    ) -> None:
        """Test that a file the hash key cannot be prepended to raises."""
        outfile = tmp_path / "io_pin_order.yaml"
        outfile.write_text("---\nX0Y0: {}\n")

        with pytest.raises(ValueError, match="single block mapping"):
            generate_IO_pin_order_config(mock_tile, outfile, fabric=mock_fabric)

    def test_generate_io_pin_order_config_edited_and_stale_raises(
        self, mock_tile: Tile, mock_fabric: Fabric, tmp_path: Path
    ) -> None:
        """Test that user edits made against an older fabric raise."""
        outfile = tmp_path / "io_pin_order.yaml"
        mock_fabric.userCLKSide = Side.SOUTH
        generate_IO_pin_order_config(mock_tile, outfile, fabric=mock_fabric)
        outfile.write_text(
            outfile.read_text().replace(
                "reverse_result: false", "reverse_result: true", 1
            )
        )

        mock_fabric.userCLKSide = Side.WEST
        with pytest.raises(StaleIOPinConfigError):
            generate_IO_pin_order_config(mock_tile, outfile, fabric=mock_fabric)

    def test_generate_io_pin_order_config_tile_structure(
        self, mock_tile: Tile, tmp_path: Path
    ) -> None:
        """Test structure of generated config for a tile."""
        outfile = tmp_path / "test_config.yaml"

        generate_IO_pin_order_config(mock_tile, outfile)

        with outfile.open() as f:
            config = yaml.safe_load(f)

        # Should have X0Y0 with all four sides
        assert "NORTH" in config["X0Y0"]
        assert "EAST" in config["X0Y0"]
        assert "SOUTH" in config["X0Y0"]
        assert "WEST" in config["X0Y0"]

    def test_generate_io_pin_order_config_with_prefix(
        self, mock_tile: Tile, tmp_path: Path
    ) -> None:
        """Test generation with prefix."""
        outfile = tmp_path / "test_config.yaml"

        generate_IO_pin_order_config(mock_tile, outfile, prefix="Pre_")

        with outfile.open() as f:
            config = yaml.safe_load(f)

        # Config should be generated (specific prefix validation would need
        # more detailed mock setup)
        assert config is not None

    def test_generate_io_pin_order_config_supertile(
        self, mocker: MockerFixture, tmp_path: Path
    ) -> None:
        """Test generation for a SuperTile."""
        # Create mock supertile
        mock_supertile = mocker.MagicMock(spec=SuperTile)
        mock_supertile.bels = []

        # Simple tilemap
        mock_tile = mocker.MagicMock(spec=Tile)
        mock_tile.pinOrderConfig = {
            Side.NORTH: PinOrderConfig(),
            Side.EAST: PinOrderConfig(),
            Side.SOUTH: PinOrderConfig(),
            Side.WEST: PinOrderConfig(),
        }
        mock_tile.bels = []

        mock_supertile.tileMap = [[mock_tile]]
        mock_supertile.get_ports_around_tile.return_value = {}

        outfile = tmp_path / "test_supertile_config.yaml"

        generate_IO_pin_order_config(mock_supertile, outfile)

        assert outfile.exists()

    def test_generate_io_pin_order_config_defaults_external_side_to_south(
        self, mock_tile: Tile, mocker: MockerFixture, tmp_path: Path
    ) -> None:
        """Test generation uses SOUTH for external ports by default."""
        bel = mocker.MagicMock()
        bel.external_input_ports = [BelPort("ext_in", IO.INPUT, 1, external=True)]
        bel.external_output_ports = []
        mock_tile.bels = [bel]

        outfile = tmp_path / "test_config.yaml"

        generate_IO_pin_order_config(mock_tile, outfile)

        with outfile.open() as f:
            config = yaml.safe_load(f)

        south_configs = config["X0Y0"]["SOUTH"]
        pin_lists = [c["pins"] for c in south_configs]
        all_pins = [pin for pins in pin_lists for pin in pins]

        assert "ext_in" in all_pins

    def test_generate_io_pin_order_config_without_fabric_uses_external_side(
        self, mock_tile: Tile, mocker: MockerFixture, tmp_path: Path
    ) -> None:
        """Test generation without fabric placement context."""
        bel = mocker.MagicMock()
        bel.external_input_ports = [BelPort("ext_in", IO.INPUT, 1, external=True)]
        bel.external_output_ports = []
        mock_tile.bels = [bel]

        outfile = tmp_path / "test_config.yaml"

        generate_IO_pin_order_config(
            mock_tile,
            outfile,
            external_port_side=Side.EAST,
        )

        with outfile.open() as f:
            config = yaml.safe_load(f)

        east_configs = config["X0Y0"]["EAST"]
        pin_lists = [c["pins"] for c in east_configs]
        all_pins = [pin for pins in pin_lists for pin in pins]

        assert "ext_in" in all_pins

    def test_generate_io_pin_order_config_external_side_handling(
        self,
        mock_tile: Tile,
        mocker: MockerFixture,
        tmp_path: Path,
    ) -> None:
        """Test that explicit external side is used for external ports."""
        bel = mocker.MagicMock()
        bel.external_input_ports = [BelPort("ext_in", IO.INPUT, 1, external=True)]
        bel.external_output_ports = []
        mock_tile.bels = [bel]

        outfile = tmp_path / "test_config.yaml"

        generate_IO_pin_order_config(
            mock_tile,
            outfile,
            external_port_side=Side.EAST,
        )

        with outfile.open() as f:
            config = yaml.safe_load(f)

        # External ports should be on EAST side
        east_configs = config["X0Y0"]["EAST"]
        pin_lists = [c["pins"] for c in east_configs]
        all_pins = [pin for pins in pin_lists for pin in pins]

        assert "ext_in" in all_pins

    def test_generate_io_pin_order_config_supertile_uses_fabric_border_side(
        self, mocker: MockerFixture, tmp_path: Path
    ) -> None:
        """SuperTile subtile sides come from fabric placement when given."""
        mock_supertile = mocker.MagicMock(spec=SuperTile)
        mock_supertile.bels = []

        mock_tile = mocker.MagicMock(spec=Tile)
        mock_tile.pinOrderConfig = {
            Side.NORTH: PinOrderConfig(),
            Side.EAST: PinOrderConfig(),
            Side.SOUTH: PinOrderConfig(),
            Side.WEST: PinOrderConfig(),
        }
        bel = mocker.MagicMock()
        bel.external_input_ports = [BelPort("ext_in", IO.INPUT, 1, external=True)]
        bel.external_output_ports = []
        mock_tile.bels = [bel]

        mock_supertile.tileMap = [[mock_tile]]
        mock_supertile.get_ports_around_tile.return_value = {"0,0": [[]]}

        mock_fabric = mocker.MagicMock(spec=Fabric)
        mock_fabric.commonWirePair = []
        mock_fabric.find_tile_positions.return_value = [(2, 0)]
        mock_fabric.determine_border_side.return_value = Side.EAST

        outfile = tmp_path / "test_config.yaml"

        generate_IO_pin_order_config(
            mock_supertile,
            outfile,
            fabric=mock_fabric,
        )

        with outfile.open() as f:
            config = yaml.safe_load(f)

        east_configs = config["X0Y0"]["EAST"]
        pin_lists = [c["pins"] for c in east_configs]
        all_pins = [pin for pins in pin_lists for pin in pins]

        assert "ext_in" in all_pins

    def test_generate_io_pin_order_config_supertile_without_fabric(
        self, mocker: MockerFixture, tmp_path: Path
    ) -> None:
        """Test SuperTile generation without fabric placement context."""
        mock_supertile = mocker.MagicMock(spec=SuperTile)
        mock_supertile.bels = []

        mock_tile = mocker.MagicMock(spec=Tile)
        mock_tile.pinOrderConfig = {
            Side.NORTH: PinOrderConfig(),
            Side.EAST: PinOrderConfig(),
            Side.SOUTH: PinOrderConfig(),
            Side.WEST: PinOrderConfig(),
        }
        bel = mocker.MagicMock()
        bel.external_input_ports = [BelPort("ext_in", IO.INPUT, 1, external=True)]
        bel.external_output_ports = []
        mock_tile.bels = [bel]

        mock_supertile.tileMap = [[mock_tile]]
        mock_supertile.get_ports_around_tile.return_value = {"0,0": [[]]}

        outfile = tmp_path / "test_config.yaml"

        generate_IO_pin_order_config(
            mock_supertile,
            outfile,
            external_port_side=Side.EAST,
        )

        with outfile.open() as f:
            config = yaml.safe_load(f)

        east_configs = config["X0Y0"]["EAST"]
        pin_lists = [c["pins"] for c in east_configs]
        all_pins = [pin for pins in pin_lists for pin in pins]

        assert "ext_in" in all_pins


class TestPinOrderConfigIntegration:
    """Integration tests for PinOrderConfig with serialization."""

    def test_config_serialization_round_trip(self) -> None:
        """Test that config can be serialized and matches expected format."""
        config = PinOrderConfig(
            min_distance=10,
            max_distance=20,
            sort_mode=PinSortMode.BUS_MAJOR,
            reverse_result=False,
        )
        config([r"Signal\[\d+\]"])

        result = config.to_dict()

        # Verify all required fields
        assert "min_distance" in result
        assert "max_distance" in result
        assert "pins" in result
        assert "sort_mode" in result
        assert "reverse_result" in result

        # Should be YAML-serializable
        yaml_str = yaml.dump(result)
        loaded = yaml.safe_load(yaml_str)

        assert loaded == result

    def test_multiple_configs_same_side(self) -> None:
        """Test multiple configs can be created for the same side."""
        config1 = PinOrderConfig()([r"Signal1\[\d+\]"])
        config2 = PinOrderConfig()([r"Signal2\[\d+\]"])

        configs = [config1.to_dict(), config2.to_dict()]

        assert len(configs) == 2
        assert configs[0]["pins"] == [r"Signal1\[\d+\]"]
        assert configs[1]["pins"] == [r"Signal2\[\d+\]"]


@pytest.mark.parametrize(
    "rows",
    [
        ["NORTH,N1BEG,0,-1,N1END,4", "SOUTH,S1BEG,0,1,S1END,4", "NORTH,Co,0,-1,Ci,1"],
        ["NORTH,Co,0,-1,Ci,1", "SOUTH,S1BEG,0,1,S1END,4", "NORTH,N1BEG,0,-1,N1END,4"],
    ],
)
def test_abutting_edges_match_regardless_of_csv_row_order(
    rows: list[str], tmp_path: Path
) -> None:
    """Pins on a shared edge come out in the same channel order on both tiles."""
    term_rows = [
        "SOUTH,S1BEG,0,1,NULL,4",
        "NORTH,NULL,0,-1,N1END,4",
        "NORTH,NULL,0,-1,Ci,1",
    ]

    def tile(name: str, lines: list[str]) -> Tile:
        return make_empty_tile(
            name, [port for line in lines for port in parse_port_line(line)[0]]
        )

    term, body = tile("N_term", term_rows), tile("Body", rows)
    fabric = make_fabric_from_grid([[term], [body]])

    def edge(t: Tile, side: Side) -> list[str]:
        generate_IO_pin_order_config(t, tmp_path / f"{t.name}.yaml", fabric=fabric)
        segments = yaml.safe_load((tmp_path / f"{t.name}.yaml").read_text())
        return [seg["pins"][0] for seg in segments["X0Y0"][side.name]][:3]

    assert edge(body, Side.NORTH) == ["Co", r"N1BEG\[\d+\]", r"S1END\[\d+\]"]
    assert edge(term, Side.SOUTH) == ["Ci", r"N1END\[\d+\]", r"S1BEG\[\d+\]"]
