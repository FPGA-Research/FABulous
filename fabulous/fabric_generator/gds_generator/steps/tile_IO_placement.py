"""Custom IO placement step for FABulous tiles."""

from importlib import resources
from typing import Literal

from librelane.common.types import Path
from librelane.config.variable import Variable
from librelane.state.state import State
from librelane.steps.common import (
    io_layer_variables,
)
from librelane.steps.odb import OdbpyStep
from librelane.steps.step import (
    MetricsUpdate,
    ViewsUpdate,
)

from fabulous.fabric_definition.define import Origin
from fabulous.fabric_generator.gds_generator.registry import register_step

FABULOUS_ORIGIN_VAR = Variable(
    "FABULOUS_ORIGIN",
    Origin,
    "Which corner of the fabric grid is (0, 0), fixing the sign of every "
    "wire y offset and a supertile's row order. Must match the parent "
    "fabric's TopLeftOrigin; under a mismatch the hardened macro's pin "
    "order and port assignment are mirrored against the fabric that "
    "instantiates it.",
    default=Origin.TOP_LEFT,
)


def _migrate_unmatched_io(x: object) -> str:
    return "unmatched_design" if x else "none"


@register_step
class FABulousTileIOPlacement(OdbpyStep):
    """Place I/O pins using a custom script.

    This step uses a custom Python script to place I/O pins according to a user-defined
    configuration file.
    """

    id = "Odb.FABulousTileIOPlacement"
    name = "FABulous I/O Placement"
    long_name = "FABulous I/O Pin Placement Script"

    config_vars = io_layer_variables + [
        Variable(
            "FABULOUS_IO_PIN_ORDER_CFG",
            Path | None,
            "Path to a custom pin configuration file.",
            default=None,
        ),
        Variable(
            "ERRORS_ON_UNMATCHED_IO",
            Literal["none", "unmatched_design", "unmatched_cfg", "both"],
            "Controls whether to emit an error in: no situation, when pins exist in "
            "the design that do not exist in the config file, when pins exist in the "
            "config file that do not exist in the design, and both respectively. "
            "`both` is recommended, as the default is only for backwards compatibility "
            "with librelane 1.",
            default="unmatched_design",  # Backwards compatible with librelane 1
            deprecated_names=[
                ("QUIT_ON_UNMATCHED_IO", _migrate_unmatched_io),
            ],
        ),
        FABULOUS_ORIGIN_VAR,
    ]

    def get_script_path(self) -> str:
        """Get the path to the I/O placement script."""
        return str(
            resources.files("fabulous.fabric_generator.gds_generator.script")
            / "tile_io_place.py"
        )

    def get_command(self) -> list[str]:
        """Get the command to run the I/O placement script."""
        length_args = []
        if self.config["IO_PIN_V_LENGTH"] is not None:
            length_args += ["--ver-length", self.config["IO_PIN_V_LENGTH"]]
        if self.config["IO_PIN_H_LENGTH"] is not None:
            length_args += ["--hor-length", self.config["IO_PIN_H_LENGTH"]]

        io_pin_order_cfg = self.config["FABULOUS_IO_PIN_ORDER_CFG"]
        if io_pin_order_cfg is None:
            raise ValueError(
                "FABULOUS_IO_PIN_ORDER_CFG must be set before IO placement"
            )

        return (
            super().get_command()
            + [
                "--config",
                io_pin_order_cfg,
                "--hor-layer",
                self.config["IO_PIN_H_LAYER"],
                "--ver-layer",
                self.config["IO_PIN_V_LAYER"],
                "--hor-width-mult",
                str(self.config["IO_PIN_H_THICKNESS_MULT"]),
                "--ver-width-mult",
                str(self.config["IO_PIN_V_THICKNESS_MULT"]),
                "--hor-extension",
                str(self.config["IO_PIN_H_EXTENSION"]),
                "--ver-extension",
                str(self.config["IO_PIN_V_EXTENSION"]),
                "--unmatched-error",
                self.config["ERRORS_ON_UNMATCHED_IO"],
                "--origin",
                Origin(self.config["FABULOUS_ORIGIN"]).value,
            ]
            + length_args
        )

    def run(self, state_in: State, **kwargs: str) -> tuple[ViewsUpdate, MetricsUpdate]:
        """Run the I/O placement step."""
        return super().run(state_in, **kwargs)
