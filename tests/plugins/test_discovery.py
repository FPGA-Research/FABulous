"""Discovery of built-in, directory, entry-point and session plugins."""

import sys
import types
from pathlib import Path

import pytest
from pytest_mock import MockerFixture

from fabulous.custom_exception import PluginError
from fabulous.fabric_definition.define import HDLType
from fabulous.fabric_generator.parser.parse_csv import parseFabricCSV
from fabulous.fabulous_settings import init_context, reset_context
from fabulous.plugins import PLUGIN_API_VERSION
from fabulous.plugins import manager as manager_module
from fabulous.plugins.manager import BuiltinPlugin, PluginManager
from tests.plugins.conftest import ParserPlugin

PARSER_PLUGIN_SRC = """
from fabulous.plugins import PLUGIN_API_VERSION, hookimpl
from fabulous.plugins.types import ParserProvider

FABULOUS_PLUGIN_API = PLUGIN_API_VERSION


@hookimpl
def fabulous_register_parsers():
    return [ParserProvider(suffix="{suffix}", parse=lambda path: path, name="{name}")]
"""

BROKEN_PLUGIN_SRCS = [
    pytest.param("raise ImportError('boom')\n", id="raises-on-import"),
    pytest.param("FABULOUS_PLUGIN_API = -1\n", id="incompatible-api"),
    pytest.param("x = 1\n", id="missing-api-declaration"),
    pytest.param(
        "from fabulous.plugins import PLUGIN_API_VERSION, hookimpl\n"
        "FABULOUS_PLUGIN_API = PLUGIN_API_VERSION\n"
        "@hookimpl\n"
        "def fabulous_register_code_generator():\n"
        "    return []\n",
        id="misspelled-hook",
    ),
    pytest.param(
        "from fabulous.plugins import PLUGIN_API_VERSION, hookimpl\n"
        "FABULOUS_PLUGIN_API = PLUGIN_API_VERSION\n"
        "@hookimpl\n"
        "def fabulous_register_code_generators():\n"
        "    raise RuntimeError('boom')\n",
        id="raises-in-hook",
    ),
]


def _write_dir_plugin(base: Path, name: str, src: str) -> Path:
    pkg = base / name
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text(src)
    return pkg


def _write_parser_plugin(base: Path, name: str, suffix: str) -> Path:
    return _write_dir_plugin(
        base, name, PARSER_PLUGIN_SRC.format(suffix=suffix, name=name)
    )


def _patch_context(
    mocker: MockerFixture, plugin_dir: Path, *, skip_broken: bool = False
) -> None:
    """Point `create()` at `plugin_dir` for directory-plugin discovery."""
    ctx = mocker.patch.object(manager_module, "get_context").return_value
    ctx.plugin_dir = plugin_dir
    ctx.skip_broken_plugins = skip_broken
    ctx.proj_dir = plugin_dir


def test_core_only_registers_default_plugins() -> None:
    manager = PluginManager.core_only()
    for plugin in BuiltinPlugin:
        assert manager.pm.get_plugin(plugin.value) is not None
    assert manager.make_writer(HDLType.VERILOG).file_extension == ".v"
    assert manager.make_writer(HDLType.VHDL).file_extension == ".vhdl"
    assert manager.make_parser(Path("fabric.csv")) is parseFabricCSV


def test_dir_scan_registers_subpackages(tmp_path: Path, mocker: MockerFixture) -> None:
    _write_parser_plugin(tmp_path, "alpha", ".a")
    _patch_context(mocker, tmp_path)
    manager = PluginManager.create()
    assert manager.make_parser(Path("fabric.a")) is not None


def test_dir_scan_is_sorted(tmp_path: Path, mocker: MockerFixture) -> None:
    _write_parser_plugin(tmp_path, "bbb", ".b")
    _write_parser_plugin(tmp_path, "aaa", ".a")
    _patch_context(mocker, tmp_path)
    manager = PluginManager.create()
    names = [n for n, _ in manager.pm.list_name_plugin() if n in {"aaa", "bbb"}]
    assert names == sorted(names)


def test_entrypoint_discovery(tmp_path: Path, mocker: MockerFixture) -> None:
    class _EntryPointPlugin(ParserPlugin):
        FABULOUS_PLUGIN_API = PLUGIN_API_VERSION

    ep_plugin = _EntryPointPlugin(suffix=".ep", name="ep")
    fake_ep = types.SimpleNamespace(name="ep", load=lambda: ep_plugin)
    mocker.patch.object(
        manager_module.importlib_metadata,
        "entry_points",
        return_value=[fake_ep],
    )
    _patch_context(mocker, tmp_path / "plugins")
    manager = PluginManager.create()
    assert manager.make_parser(Path("fabric.ep")) is not None


def test_session_plugin_dir(tmp_path: Path, mocker: MockerFixture) -> None:
    _write_parser_plugin(tmp_path, "sess", ".s")
    _patch_context(mocker, tmp_path / "plugins")
    manager = PluginManager.create(extra_plugins=(str(tmp_path / "sess"),))
    assert manager.make_parser(Path("fabric.s")) is not None


@pytest.mark.parametrize("src", BROKEN_PLUGIN_SRCS)
def test_broken_plugin_strict_aborts_naming_it(
    src: str, tmp_path: Path, mocker: MockerFixture
) -> None:
    """Without `skip_broken`, any broken plugin aborts discovery by name."""
    _write_dir_plugin(tmp_path, "broke", src)
    _patch_context(mocker, tmp_path, skip_broken=False)

    with pytest.raises(PluginError) as exc:
        PluginManager.create()

    assert "broke" in str(exc.value)


@pytest.mark.parametrize("src", BROKEN_PLUGIN_SRCS)
def test_broken_plugin_lenient_drops_only_it(
    src: str, tmp_path: Path, mocker: MockerFixture
) -> None:
    """Under `skip_broken`, only the broken plugin is dropped.

    The provider hooks aggregate across plugins, so a raising implementation
    would otherwise empty the registry it contributes to and take the built-in
    generators with it.
    """
    _write_dir_plugin(tmp_path, "broke", src)
    _patch_context(mocker, tmp_path, skip_broken=True)

    manager = PluginManager.create()

    assert manager.pm.get_plugin("broke") is None
    assert manager.make_writer(HDLType.VERILOG).file_extension == ".v"


def test_lenient_drop_removes_providers_already_folded(
    tmp_path: Path, mocker: MockerFixture
) -> None:
    """A plugin dropped in a later hook leaves nothing from its earlier hooks.

    The code-generator registry is folded before the parser hook raises, so
    without a rebuild the dropped plugin's generator would stay usable.
    """
    _write_dir_plugin(
        tmp_path,
        "half",
        "from fabulous.fabric_definition.define import HDLType\n"
        "from fabulous.plugins import PLUGIN_API_VERSION, hookimpl\n"
        "from fabulous.plugins.types import CodeGeneratorProvider\n"
        "FABULOUS_PLUGIN_API = PLUGIN_API_VERSION\n"
        "@hookimpl\n"
        "def fabulous_register_code_generators():\n"
        "    return [CodeGeneratorProvider(\n"
        "        hdl_type=HDLType.SYSTEM_VERILOG, factory=object, name='half'\n"
        "    )]\n"
        "@hookimpl\n"
        "def fabulous_register_parsers():\n"
        "    raise RuntimeError('boom')\n",
    )
    _patch_context(mocker, tmp_path, skip_broken=True)

    manager = PluginManager.create()

    assert manager.pm.get_plugin("half") is None
    with pytest.raises(PluginError):
        manager.make_writer(HDLType.SYSTEM_VERILOG)


def test_package_plugin_resolves_relative_import(
    tmp_path: Path, mocker: MockerFixture
) -> None:
    """A multi-file plugin package may import its own submodules.

    Executing the module without a `sys.modules` entry leaves the relative
    import with no parent package to resolve against.
    """
    pkg = _write_dir_plugin(
        tmp_path,
        "multi",
        "from fabulous.plugins import PLUGIN_API_VERSION\n"
        "from .provider import fabulous_register_parsers\n"
        "FABULOUS_PLUGIN_API = PLUGIN_API_VERSION\n",
    )
    (pkg / "provider.py").write_text(
        PARSER_PLUGIN_SRC.format(suffix=".m", name="multi")
    )
    _patch_context(mocker, tmp_path)

    manager = PluginManager.create()

    assert manager.make_parser(Path("fabric.m")) is not None


def test_same_named_package_plugins_use_their_own_submodules(
    tmp_path: Path, mocker: MockerFixture
) -> None:
    """Relative imports stay within the plugin package for each project."""
    for project_name, suffix in (("first", ".first"), ("second", ".second")):
        project_dir = tmp_path / project_name
        pkg = _write_dir_plugin(
            project_dir,
            "hello",
            "from fabulous.plugins import PLUGIN_API_VERSION\n"
            "from .provider import fabulous_register_parsers\n"
            "FABULOUS_PLUGIN_API = PLUGIN_API_VERSION\n",
        )
        (pkg / "provider.py").write_text(
            PARSER_PLUGIN_SRC.format(suffix=suffix, name=project_name)
        )
        _patch_context(mocker, project_dir)
        manager = PluginManager.create()

        assert callable(manager.make_parser(Path(f"fabric{suffix}")))


@pytest.mark.parametrize(
    ("name", "source", "skip_broken"),
    [
        pytest.param("halfdead", "raise ImportError('boom')", True, id="failed-load"),
        pytest.param(
            "livedead",
            PARSER_PLUGIN_SRC.format(suffix=".d", name="d"),
            False,
            id="loaded",
        ),
    ],
)
def test_path_plugin_never_occupies_a_top_level_module_name(
    tmp_path: Path, mocker: MockerFixture, name: str, source: str, skip_broken: bool
) -> None:
    """A plugin directory must not shadow a real module that shares its name.

    Loading enters the module in `sys.modules` so its own relative imports
    resolve, so the entry is prefixed: an unprefixed one would replace a real
    module of that name for the rest of the process, and a failed load would
    then delete the real one on the way out.
    """
    _write_dir_plugin(tmp_path, name, source)
    _patch_context(mocker, tmp_path, skip_broken=skip_broken)

    PluginManager.create()

    assert name not in sys.modules


def test_skip_broken_defaults_to_the_setting(
    tmp_path: Path, mocker: MockerFixture
) -> None:
    """`create(skip_broken=None)` reads `skip_broken_plugins` off the context."""
    _write_dir_plugin(tmp_path, "broke", "raise ImportError('boom')")
    _patch_context(mocker, tmp_path, skip_broken=True)

    manager = PluginManager.create(skip_broken=None)

    assert manager.pm.get_plugin("broke") is None


@pytest.mark.parametrize("api_mode", [False, True], ids=["project", "api-mode"])
@pytest.mark.parametrize(
    ("plugin_dir_env", "raises"),
    [
        pytest.param(None, False, id="default-missing-skipped"),
        pytest.param("missing_plugins", True, id="explicit-missing-raises"),
    ],
)
def test_missing_plugin_dir(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    api_mode: bool,
    plugin_dir_env: str | None,
    raises: bool,
) -> None:
    """Only an explicit `FAB_PLUGIN_DIR` that is not a directory fails discovery."""
    monkeypatch.delenv("FAB_PLUGIN_DIR", raising=False)
    if plugin_dir_env is not None:
        monkeypatch.setenv("FAB_PLUGIN_DIR", str(project / plugin_dir_env))
    reset_context()
    init_context(project, api_mode=api_mode)

    if raises:
        with pytest.raises(PluginError, match="is not a directory"):
            PluginManager.create()
    else:
        PluginManager.create()
