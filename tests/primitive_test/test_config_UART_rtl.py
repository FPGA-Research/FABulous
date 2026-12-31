"""RTL behavior validation for config_UART module using cocotb."""

from pathlib import Path
from typing import Protocol

import cocotb
from cocotb.clock import Clock
from cocotb.handle import LogicObject
from cocotb.triggers import ClockCycles, FallingEdge

from tests.conftest import VERILOG_SOURCE_PATH, VHDL_SOURCE_PATH, CocotbRunner

# The receiver spends ComRate + 1 clocks on each bit, ComRate is 217 by default.
CLOCKS_PER_BIT = 218
HEADER = b"\x00\xaa\xff"
COMMAND_BINARY = b"\x01"
COMMAND_HEX = b"\x81"  # The MSB selects "hex" in "auto" mode


class ConfigUartProtocol(Protocol):
    """Protocol defining the config_UART module interface."""

    # Inputs
    CLK: LogicObject  # Clock (handle)
    reset_n: LogicObject  # Active-low reset, Verilog template (handle)
    resetn: LogicObject  # Active-low reset, VHDL template (handle)
    Rx: LogicObject  # UART input (handle)

    # Outputs
    WriteData: LogicObject  # [31:0] configuration word (handle)
    WriteStrobe: LogicObject  # High for one clock per word (handle)
    ReceiveLED: LogicObject  # Receive status (handle)


def test_config_uart_verilog_rtl(cocotb_runner: CocotbRunner) -> None:
    """Test the config_UART module with Verilog source."""
    cocotb_runner(
        sources=[VERILOG_SOURCE_PATH / "Fabric" / "config_UART.v"],
        hdl_top_level="config_UART",
        test_module_path=Path(__file__),
    )


def test_config_uart_vhdl_rtl(cocotb_runner: CocotbRunner) -> None:
    """Test the config_UART module with VHDL source."""
    cocotb_runner(
        sources=[VHDL_SOURCE_PATH / "Fabric" / "config_UART.vhdl"],
        hdl_top_level="config_UART",
        test_module_path=Path(__file__),
    )


async def setup_dut(dut: ConfigUartProtocol) -> list[int]:
    """Reset the module and return a list that collects every written word."""
    reset = dut.reset_n if hasattr(dut, "reset_n") else dut.resetn
    cocotb.start_soon(Clock(dut.CLK, 10, "ns").start())
    dut.Rx.value = 1
    reset.value = 0
    await ClockCycles(dut.CLK, 4)
    assert dut.ReceiveLED.value == 0
    reset.value = 1
    await ClockCycles(dut.CLK, 4)

    words: list[int] = []

    async def collect_words() -> None:
        while True:
            await FallingEdge(dut.CLK)
            if dut.WriteStrobe.value == 1:
                words.append(int(dut.WriteData.value))

    cocotb.start_soon(collect_words())
    return words


async def send_frame(dut: ConfigUartProtocol, command: bytes, data: bytes) -> None:
    """Send the ID header, the command byte and the data over `Rx`."""
    for byte in HEADER + command + data:
        # Start bit, 8 data bits (LSB first), stop bit
        for bit in [0, *((byte >> i & 1) for i in range(8)), 1]:
            dut.Rx.value = bit
            await ClockCycles(dut.CLK, CLOCKS_PER_BIT)
    await ClockCycles(dut.CLK, CLOCKS_PER_BIT)


@cocotb.test
async def cocotb_test_config_uart_binary_word(dut: ConfigUartProtocol) -> None:
    """Four raw bytes form one word in "binary" mode."""
    words = await setup_dut(dut)
    await send_frame(dut, COMMAND_BINARY, bytes.fromhex("DEADBEEF01234567"))
    assert words == [0xDEADBEEF, 0x01234567]


@cocotb.test
async def cocotb_test_config_uart_hex_mode_word(dut: ConfigUartProtocol) -> None:
    """Eight ASCII hex digits form one word in "hex" mode."""
    words = await setup_dut(dut)
    await send_frame(dut, COMMAND_HEX, b"DEADbeef01234567")
    assert words == [0xDEADBEEF, 0x01234567]


@cocotb.test
async def cocotb_test_config_uart_hex_mode_line_breaks(
    dut: ConfigUartProtocol,
) -> None:
    """Characters between two bytes that are not hex digits are skipped."""
    words = await setup_dut(dut)
    await send_frame(dut, COMMAND_HEX, b"DEAD\r\nBEEF\r\n89ABCDEF\r\n")
    assert words == [0xDEADBEEF, 0x89ABCDEF]
