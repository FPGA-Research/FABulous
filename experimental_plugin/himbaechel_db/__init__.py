"""Register the experimental Himbächel chip database exporter."""

from functools import partial

from pydantic import Field
from pydantic_settings import SettingsConfigDict

from fabulous.fabric_definition.define import PnRTool
from fabulous.fabulous_settings import PluginSettings, get_context
from fabulous.plugins import PLUGIN_API_VERSION, hookimpl
from fabulous.plugins.types import PnRModelProvider

from .export import generate_chipdb

FABULOUS_PLUGIN_API = PLUGIN_API_VERSION


class HimbaechelSettings(PluginSettings):
    """Settings for the Himbächel database plugin."""

    group = "himbaechel"
    model_config = SettingsConfigDict(env_prefix="FAB_HIMBAECHEL__")
    backend: str = Field(default=f"{PnRTool.NEXTPNR}-himbaechel", min_length=1)
    fasm_names: bool = False


@hookimpl
def fabulous_register_settings() -> type[PluginSettings]:
    """Register the plugin settings."""
    return HimbaechelSettings


@hookimpl
def fabulous_register_pnr_models() -> list[PnRModelProvider]:
    """Register the configured Himbächel backend."""
    settings = HimbaechelSettings(_env_file=get_context().env_files)
    return [
        PnRModelProvider(
            tool=settings.backend,
            generate=partial(generate_chipdb, fasm_names=settings.fasm_names),
            supports_timing=False,
            name="Experimental nextpnr Himbächel",
        )
    ]
