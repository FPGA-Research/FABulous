"""FABulousAPI resolves parsers via the manager and fires the lifecycle hook."""

from pathlib import Path

import pytest
from pytest_mock import MockerFixture

from fabulous.custom_exception import PluginError
from fabulous.fabric_generator.code_generator.code_generator_verilog import (
    VerilogCodeGenerator,
)
from fabulous.fabulous_api import FABulousAPI
from fabulous.plugins import hookspecs
from fabulous.plugins.manager import PluginManager


def test_loadfabric_unknown_suffix_raises(tmp_path: Path) -> None:
    manager = PluginManager.core_only()
    api = FABulousAPI(VerilogCodeGenerator(), plugin_manager=manager)
    bad = tmp_path / "fabric.unknown"
    bad.write_text("")
    with pytest.raises(PluginError):
        api.load_fabric(bad)


def test_loadfabric_fires_after_fabric_loaded(
    mocker: MockerFixture, tmp_path: Path
) -> None:
    manager = PluginManager.core_only()

    seen: list[FABulousAPI] = []

    class _Spy:
        @hookspecs.hookimpl
        def fabulous_after_fabric_loaded(self, api: FABulousAPI) -> None:
            seen.append(api)

    manager.pm.register(_Spy(), name="spy")

    api = FABulousAPI(VerilogCodeGenerator(), plugin_manager=manager)
    fabric_file = tmp_path / "fabric.csv"
    mocker.patch.object(manager, "make_parser", return_value=lambda _path: "FABRIC")
    mocker.patch("fabulous.fabulous_api.GeometryGenerator", return_value=object())
    api.load_fabric(fabric_file)
    assert seen == [api]
    assert api.fabric == "FABRIC"
