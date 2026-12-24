"""Integration check for the experimental Himbächel chip database exporter."""

import json
import shutil
from hashlib import sha256
from pathlib import Path

import pytest
from typer.testing import CliRunner

from fabulous import fabulous as entry


@pytest.mark.parametrize(
    ("configured_backend", "backend", "origin_tile", "fasm_names"),
    [
        (None, "nextpnr-himbaechel", "NULL", True),
        ("custom-chipdb", "custom-chipdb", "NULL", False),
        (None, "nextpnr-himbaechel", "W_IO", True),
    ],
)
def test_export_himbaechel_chipdb(
    project: Path,
    pytestconfig: pytest.Config,
    monkeypatch: pytest.MonkeyPatch,
    configured_backend: str | None,
    backend: str,
    origin_tile: str,
    fasm_names: bool,
) -> None:
    if shutil.which("bbasm") is None:
        pytest.skip("Put nextpnr's `bbasm` executable on PATH")

    monkeypatch.setenv("FAB_HIMBAECHEL__FASM_NAMES", str(fasm_names))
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
            f"gen_all_tile; gen_routing_model --backend {backend}",
        ],
        catch_exceptions=False,
    )

    assert result.exit_code == 0, result.output
    chipdb = project / ".FABulous" / "chipdb-fabulous.bin"
    assert chipdb.is_file(), result.output

    names_file = project / ".FABulous" / "fasm-names.json"
    assert names_file.is_file() == fasm_names
    if not fasm_names:
        return
    names = json.loads(names_file.read_text())
    assert names["chipdb_sha256"] == sha256(chipdb.read_bytes()).hexdigest()
    [logic] = [
        tile_type for tile_type in names["tile_types"].values() if tile_type["luts"]
    ]
    assert list(logic["luts"]) == list("ABCDEFGH")
    [lut] = logic["luts"]["A"]
    assert lut["outputs"][0]["inputs"] == ["I0", "I1", "I2", "I3"]
    assert {"A.FF", "A.INIT", "A.INIT[15]", "J_l_AB_END0.LA_I0"} <= set(
        logic["features"]
    )
