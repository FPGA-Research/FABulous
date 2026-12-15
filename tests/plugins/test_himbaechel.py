"""Integration check for the experimental Himbächel chip database exporter."""

import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from fabulous import fabulous as entry


@pytest.mark.parametrize(
    ("configured_backend", "backend", "origin_tile"),
    [
        (None, "nextpnr-himbaechel", "NULL"),
        ("custom-chipdb", "custom-chipdb", "NULL"),
        (None, "nextpnr-himbaechel", "W_IO"),
    ],
)
def test_export_himbaechel_chipdb(
    project: Path,
    pytestconfig: pytest.Config,
    monkeypatch: pytest.MonkeyPatch,
    configured_backend: str | None,
    backend: str,
    origin_tile: str,
) -> None:
    if shutil.which("bbasm") is None:
        pytest.skip("Put nextpnr's `bbasm` executable on PATH")

    if configured_backend is not None:
        monkeypatch.setenv("FAB_HIMBAECHEL__BACKEND", configured_backend)
    fabric_csv = project / "fabric.csv"
    fabric = fabric_csv.read_text()
    assert "\nNULL,N_term_single," in fabric
    fabric_csv.write_text(fabric.replace("\nNULL,N_term", f"\n{origin_tile},N_term", 1))
    plugin = pytestconfig.rootpath / "experimental_plugin/himbaechel_db"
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
