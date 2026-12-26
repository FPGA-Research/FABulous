"""The top-level `FABulous plugins` group shares the management operations."""

from importlib.metadata import version
from pathlib import Path

import pytest
from dotenv import set_key
from pytest_mock import MockerFixture
from typer.testing import CliRunner

from fabulous import fabulous as entry
from fabulous import fabulous_settings

runner = CliRunner()


def test_plugins_group_skips_project_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The `plugins` group runs without a scaffolded FABulous project.

    Outside a project there is no `.FABulous` to validate against, so the
    context is built in `api_mode` and the group still lists its built-ins.
    """
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(entry.app, ["plugins", "list"], catch_exceptions=False)

    assert result.exit_code == 0
    assert "fabulous.fabric_generator.parser.plugin" in result.stdout


def test_plugins_group_honours_explicit_project_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--project-dir` must reach discovery, not be silently dropped.

    The project holds a directory plugin, which only appears in the listing
    if discovery ran against the passed directory rather than the cwd.
    """
    (tmp_path / ".FABulous").mkdir()
    env_file = tmp_path / ".FABulous" / ".env"
    env_file.touch()
    set_key(env_file, "FAB_PROJ_VERSION", version("FABulous-FPGA"))
    plugin_dir = tmp_path / "plugins" / "demo_plug"
    plugin_dir.mkdir(parents=True)
    (plugin_dir / "__init__.py").write_text(
        "from fabulous.plugins import PLUGIN_API_VERSION\n"
        "FABULOUS_PLUGIN_API = PLUGIN_API_VERSION\n"
    )
    monkeypatch.chdir(tmp_path.parent)

    result = runner.invoke(
        entry.app,
        ["--project-dir", str(tmp_path), "plugins", "list"],
        catch_exceptions=False,
    )

    assert result.exit_code == 0
    assert "demo_plug" in result.stdout


def test_plugins_group_reads_plugin_dir_from_env_outside_a_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`FAB_PLUGIN_DIR` reaches discovery even when no project is present.

    Outside a project the context is built without the settings sources, so
    the discovery settings have to be read from the environment explicitly.
    """
    plugin_dir = tmp_path / "elsewhere" / "env_plug"
    plugin_dir.mkdir(parents=True)
    (plugin_dir / "__init__.py").write_text(
        "from fabulous.plugins import PLUGIN_API_VERSION\n"
        "FABULOUS_PLUGIN_API = PLUGIN_API_VERSION\n"
    )
    (tmp_path / "cwd").mkdir()
    monkeypatch.chdir(tmp_path / "cwd")
    monkeypatch.setenv("FAB_PLUGIN_DIR", str(plugin_dir.parent))

    result = runner.invoke(entry.app, ["plugins", "list"], catch_exceptions=False)

    assert result.exit_code == 0
    assert "env_plug" in result.stdout


@pytest.mark.parametrize("broken_project", [False, True])
@pytest.mark.parametrize("command", ["start-fabulator", "fabulator"])
def test_start_fabulator_from_the_cli(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mocker: MockerFixture,
    command: str,
    broken_project: bool,
) -> None:
    """FABulator starts detached, found via the global .env.

    A project in the cwd that fails to load (here: no FAB_PROJ_VERSION) must
    not stop the GUI from opening.
    """
    (tmp_path / "pom.xml").touch()
    if broken_project:
        (tmp_path / ".FABulous").mkdir()
    monkeypatch.chdir(tmp_path)
    user_config_dir = fabulous_settings.FAB_USER_CONFIG_DIR
    user_config_dir.mkdir(parents=True, exist_ok=True)
    set_key(user_config_dir / ".env", "FAB_FABULATOR_ROOT", str(tmp_path))
    mocker.patch("fabulous.fabulous_repl.helper.shutil.which", return_value="mvn")
    popen = mocker.patch("fabulous.fabulous_repl.helper.subprocess.Popen")

    result = runner.invoke(entry.app, [command], catch_exceptions=False)

    assert result.exit_code == 0
    assert popen.call_args.args[0][2] == str(tmp_path / "pom.xml")
    assert popen.call_args.kwargs["start_new_session"]
    assert popen.call_args.kwargs["close_fds"] is False
    assert (user_config_dir / "fabulator.log").is_file()
