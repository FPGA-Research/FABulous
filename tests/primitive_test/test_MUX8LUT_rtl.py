"""RTL behavior validation for MUX8LUT_frame_config_mux module using cocotb."""

from decimal import Decimal
from pathlib import Path
from random import randint
from typing import Protocol

import cocotb
from cocotb.handle import LogicObject
from cocotb.triggers import Timer

from tests.conftest import VERILOG_SOURCE_PATH, VHDL_SOURCE_PATH, CocotbRunner


class MUX8LUTProtocol(Protocol):
    """Protocol defining the MUX8LUT_frame_config_mux module interface."""

    # Inputs
    A: LogicObject  # MUX input A (handle)
    B: LogicObject  # MUX input B (handle)
    C: LogicObject  # MUX input C (handle)
    D: LogicObject  # MUX input D (handle)
    E: LogicObject  # MUX input E (handle)
    F: LogicObject  # MUX input F (handle)
    G: LogicObject  # MUX input G (handle)
    H: LogicObject  # MUX input H (handle)
    S: LogicObject  # [3:0] Select signals (handle)
    ConfigBits: LogicObject  # [NoConfigBits-1:0] Configuration bits (handle)
    UserCLK: LogicObject  # Clock (for setup compatibility) (handle)

    # Outputs
    M_AB: LogicObject  # MUX output AB (handle)
    M_AD: LogicObject  # MUX output AD (handle)
    M_AH: LogicObject  # MUX output AH (handle)
    M_EF: LogicObject  # MUX output EF (handle)


def test_mux8lut_verilog_rtl(cocotb_runner: CocotbRunner) -> None:
    """Test the MUX8LUT_frame_config_mux module with Verilog source."""
    cocotb_runner(
        sources=[
            VERILOG_SOURCE_PATH / "Fabric" / "models_pack.v",  # Include custom modules
            VERILOG_SOURCE_PATH / "Tile" / "LUT4AB" / "MUX8LUT_frame_config_mux.v",
        ],
        hdl_top_level="MUX8LUT_frame_config_mux",
        test_module_path=Path(__file__),
    )


def test_mux8lut_vhdl_rtl(cocotb_runner: CocotbRunner) -> None:
    """Test the MUX8LUT_frame_config_mux module with VHDL source."""
    cocotb_runner(
        sources=[
            VHDL_SOURCE_PATH / "Tile" / "LUT4AB" / "MUX8LUT_frame_config_mux.vhdl",
            VHDL_SOURCE_PATH / "Fabric" / "models_pack.vhdl",  # Include custom modules
        ],
        hdl_top_level="mux8lut_frame_config_mux",  # GHDL converts to lowercase
        test_module_path=Path(__file__),
    )


class MUX8LUTModel:
    """
    Accurate software model for MUX8LUT_frame_config_mux module.

    This model implements the exact HDL behavior including all intermediate
    signals and proper cus_mux21 primitive logic: X = S ? A1 : A0
    """

    _A = 0
    _B = 0
    _C = 0
    _D = 0
    _E = 0
    _F = 0
    _G = 0
    _H = 0
    _S = 0  # 4-bit select
    _ConfigBits = 0  # 2-bit configuration

    @property
    def a(self) -> int:
        """Input A."""
        return self._A

    @a.setter
    def a(self, value: int) -> None:
        self._A = value & 1  # Ensure single bit

    @property
    def b(self) -> int:
        """Input B."""
        return self._B

    @b.setter
    def b(self, value: int) -> None:
        self._B = value & 1  # Ensure single bit

    @property
    def c(self) -> int:
        """Input C."""
        return self._C

    @c.setter
    def c(self, value: int) -> None:
        self._C = value & 1  # Ensure single bit

    @property
    def d(self) -> int:
        """Input D."""
        return self._D

    @d.setter
    def d(self, value: int) -> None:
        self._D = value & 1  # Ensure single bit

    @property
    def e(self) -> int:
        """Input E."""
        return self._E

    @e.setter
    def e(self, value: int) -> None:
        self._E = value & 1  # Ensure single bit

    @property
    def f(self) -> int:
        """Input F."""
        return self._F

    @f.setter
    def f(self, value: int) -> None:
        self._F = value & 1  # Ensure single bit

    @property
    def g(self) -> int:
        """Input G."""
        return self._G

    @g.setter
    def g(self, value: int) -> None:
        self._G = value & 1  # Ensure single bit

    @property
    def h(self) -> int:
        """Input H."""
        return self._H

    @h.setter
    def h(self, value: int) -> None:
        self._H = value & 1  # Ensure single bit

    @property
    def s(self) -> int:
        """4-bit select signal."""
        return self._S

    @s.setter
    def s(self, value: int) -> None:
        self._S = value & 0xF  # Ensure 4-bit value

    @property
    def config_bits(self) -> int:
        """2-bit configuration bits."""
        return self._ConfigBits

    @config_bits.setter
    def config_bits(self, value: int) -> None:
        self._ConfigBits = value & 0x3  # Ensure 2-bit value

    @classmethod
    def mux2(cls, a: int, b: int, s: int) -> int:
        return b if (s & 1) else a

    @property
    def _s0(self) -> int:
        return self.s & 1

    @property
    def _s1(self) -> int:
        return (self.s >> 1) & 1

    @property
    def _s2(self) -> int:
        return (self.s >> 2) & 1

    @property
    def _s3(self) -> int:
        return (self.s >> 3) & 1

    @property
    def _c0(self) -> int:
        return self.config_bits & 1

    @property
    def _c1(self) -> int:
        return (self.config_bits >> 1) & 1

    @property
    def _ab(self) -> int:
        return self.mux2(self.a, self.b, self._s0)

    @property
    def _cd(self) -> int:
        return self.mux2(self.c, self.d, self._s_cd)

    @property
    def _ef(self) -> int:
        return self.mux2(self.e, self.f, self._s_ef)

    @property
    def _gh(self) -> int:
        return self.mux2(self.g, self.h, self._s_gh)

    @property
    def _s_cd(self) -> int:
        return self.mux2(self._s1, self._s0, self._c0)

    @property
    def _s_ef(self) -> int:
        return self.mux2(self._s2, self._s0, self._c1)

    @property
    def _s_gh(self) -> int:
        return self.mux2(self._s_eh, self._s_ef, self._c0)

    @property
    def _s_eh(self) -> int:
        return self.mux2(self._s3, self._s1, self._c1)

    @property
    def _ad(self) -> int:
        return self.mux2(self._ab, self._cd, self._s1)

    @property
    def _eh(self) -> int:
        return self.mux2(self._ef, self._gh, self._s_eh)

    @property
    def _ah(self) -> int:
        return self.mux2(self._ad, self._eh, self._s3)

    @property
    def _eh_gh(self) -> int:
        return self.mux2(self._gh, self._eh, self._c0)

    @property
    def m_ab(self) -> int:
        return self._ab

    @property
    def m_ad(self) -> int:
        return self.mux2(self._cd, self._ad, self._c0)

    @property
    def m_ah(self) -> int:
        return self.mux2(self._eh_gh, self._ah, self._c1)

    @property
    def m_ef(self) -> int:
        return self._ef


async def setup_dut(dut: MUX8LUTProtocol) -> None:
    """
    Common setup for all tests with proper CocoTB timing.

    Initializes all inputs and allows proper propagation delays
    for combinational logic stabilization.
    """
    # Initialize all inputs to known state
    input_signals = [dut.A, dut.B, dut.C, dut.D, dut.E, dut.F, dut.G, dut.H]
    for _signal in input_signals:
        pass

    # Initialize control signals
    dut.S.value = 0  # 4-bit select signal
    dut.ConfigBits.value = 0  # 2-bit configuration

    # CocoTB timing: Allow combinational logic to stabilize
    # Use proper timing delays for signal propagation
    await Timer(Decimal(50), unit="ps")  # Initial stabilization


@cocotb.test
async def cocotb_test_mux8lut_selection(dut: MUX8LUTProtocol) -> None:
    """Test basic MUX selection functionality with proper CocoTB timing."""
    dut.A.value = 0
    dut.B.value = 1
    dut.C.value = 0
    dut.D.value = 1
    dut.E.value = 0
    dut.F.value = 1
    dut.G.value = 0
    dut.H.value = 1
    dut.ConfigBits.value = 0  # c1=0, c0=0
    dut.S.value = 0  # Select input A
    await Timer(Decimal(20), unit="ps")  # Allow propagation
    assert int(dut.M_AB.value) == 0, f"M_AB expected 0, got {int(dut.M_AB.value)}"
    assert int(dut.M_AD.value) == 0, f"M_AD expected 0, got {int(dut.M_AD.value)}"
    assert int(dut.M_AH.value) == 0, f"M_AH expected 0, got {int(dut.M_AH.value)}"
    assert int(dut.M_EF.value) == 0, f"M_EF expected 0, got {int(dut.M_EF.value)}"

    model = MUX8LUTModel()

    for s in range(16):  # 4-bit select supports 0-15
        for c in range(4):  # 2-bit config supports 0-3
            # Set inputs in both DUT and model
            dut.A.value = model.a = randint(0, 1)
            dut.B.value = model.b = randint(0, 1)
            dut.C.value = model.c = randint(0, 1)
            dut.D.value = model.d = randint(0, 1)
            dut.E.value = model.e = randint(0, 1)
            dut.F.value = model.f = randint(0, 1)
            dut.G.value = model.g = randint(0, 1)
            dut.H.value = model.h = randint(0, 1)

            # Set select and config in both DUT and model
            dut.S.value = model.s = s
            dut.ConfigBits.value = model.config_bits = c

            # CocoTB timing: Allow signal propagation through combinational logic
            await Timer(Decimal(20), unit="ps")

            # Check all MUX outputs
            assert int(dut.M_AB.value) == model.m_ab, (
                f"Select {s}, Config {c}: M_AB expected {model.m_ab}, "
                f"got {int(dut.M_AB.value)}"
            )
            assert int(dut.M_AD.value) == model.m_ad, (
                f"Select {s}, Config {c}: M_AD expected {model.m_ad}, "
                f"got {int(dut.M_AD.value)}"
            )
            assert int(dut.M_AH.value) == model.m_ah, (
                f"Select {s}, Config {c}: M_AH expected {model.m_ah}, "
                f"got {int(dut.M_AH.value)}"
            )
            assert int(dut.M_EF.value) == model.m_ef, (
                f"Select {s}, Config {c}: M_EF expected {model.m_ef}, "
                f"got {int(dut.M_EF.value)}"
            )
