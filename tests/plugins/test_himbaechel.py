"""Integration check for the experimental Himbächel chip database exporter."""

import os
import subprocess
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
    nextpnr = os.environ.get("NEXTPNR_HIMBAECHEL_TEST_BIN")
    if nextpnr is None:
        pytest.skip("Set NEXTPNR_HIMBAECHEL_TEST_BIN to a FABulous Himbächel build")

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
    subprocess.run(
        [nextpnr, "--device", "FABulous", "--chipdb", str(chipdb), "--test"],
        check=True,
    )
