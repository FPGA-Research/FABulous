"""Tests for the top wrapper generation (`gen_top_wrapper` module)."""

from collections.abc import Callable
from pathlib import Path

import pytest

from fabulous.custom_exception import InvalidFabricDefinitionError
from fabulous.fabric_definition.fabric import Fabric
from fabulous.fabric_definition.tile import Tile
from fabulous.fabric_generator.code_generator.code_generator import CodeGenerator
from fabulous.fabric_generator.gen_fabric.gen_top_wrapper import generate_top_wrapper
from tests.conftest import make_empty_tile, make_fabric_from_grid


def _fabric_from_bits(row_bits: list[int], fabric_dir: Path) -> Fabric:
    """Build a single-column Fabric from the config-bit count of each row."""
    grid: list[list[Tile | None]] = [
        [make_empty_tile(f"T{y}", config_bits=bits)] for y, bits in enumerate(row_bits)
    ]
    return make_fabric_from_grid(grid, fabric_dir=fabric_dir)


@pytest.mark.parametrize(
    ("row_bits", "config_rows", "frame_data"),
    [
        pytest.param(
            [0, 4, 4, 0],
            2,
            "{32'h12345678,FrameRegister,32'h12345678}",
            id="interior-only",
        ),
        pytest.param([1, 4, 4, 0], 4, "FrameRegister", id="top-row"),
        pytest.param([0, 4, 4, 1], 4, "FrameRegister", id="bottom-row"),
    ],
)
def test_border_rows_with_config_bits_get_frame_data(
    row_bits: list[int],
    config_rows: int,
    frame_data: str,
    tmp_path: Path,
    code_generator_factory: Callable[[str, str], CodeGenerator],
) -> None:
    """The wrapper configures the border rows exactly when they hold config bits."""
    writer = code_generator_factory(".v", "eFPGA_top")
    generate_top_wrapper(writer, _fabric_from_bits(row_bits, tmp_path))
    rtl = writer.out_file_name.read_text()

    assert f"parameter NumberOfRows={config_rows}," in rtl
    assert rtl.count("inst_Frame_Data_Reg_") == config_rows
    assert f"assign FrameData = {frame_data};" in rtl


@pytest.mark.parametrize(
    "row_bits",
    [
        pytest.param([1] + [4] * 29, id="30-rows-border-config"),
        pytest.param([0] + [4] * 30 + [0], id="32-rows-interior-only"),
    ],
)
def test_maximum_row_count_is_accepted(
    row_bits: list[int],
    tmp_path: Path,
    code_generator_factory: Callable[[str, str], CodeGenerator],
) -> None:
    """Both layouts can use row select values up to 30."""
    writer = code_generator_factory(".v", "eFPGA_top")
    generate_top_wrapper(writer, _fabric_from_bits(row_bits, tmp_path))

    assert "parameter NumberOfRows=30," in writer.out_file_name.read_text()


def test_too_many_rows_for_border_config_raises(
    tmp_path: Path, code_generator_factory: Callable[[str, str], CodeGenerator]
) -> None:
    """Row 31 cannot be selected, as that row select value means no row."""
    fabric = _fabric_from_bits([1] + [4] * 30, tmp_path)
    with pytest.raises(InvalidFabricDefinitionError, match="limits it to 30 rows"):
        generate_top_wrapper(code_generator_factory(".v", "eFPGA_top"), fabric)
