"""Integration check for the experimental Himbächel chip database exporter."""

import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from fabulous import fabulous as entry


@pytest.mark.parametrize(
    ("configured_backend", "backend"),
    [(None, "nextpnr-himbaechel"), ("custom-chipdb", "custom-chipdb")],
)
def test_export_himbaechel_chipdb(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    configured_backend: str | None,
    backend: str,
) -> None:
    if shutil.which("bbasm") is None:
        pytest.skip("Put nextpnr's `bbasm` executable on PATH")

    if configured_backend is not None:
        monkeypatch.setenv("FAB_HIMBAECHEL__BACKEND", configured_backend)
    plugin = Path(__file__).resolve().parents[2] / "experimental_plugin/himbaechel_db"
    result = CliRunner().invoke(
        entry.app,
        [
            "-p",
            str(project),
            "run",
            "--plugin",
            str(plugin),
            f"gen_routing_model --backend {backend}",
        ],
        catch_exceptions=False,
    )

    assert result.exit_code == 0, result.output
    chipdb = project / ".FABulous" / "chipdb-fabulous.bin"
    assert chipdb.is_file(), result.output
