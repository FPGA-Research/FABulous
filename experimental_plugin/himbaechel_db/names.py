"""Write the FASM names of a FABulous fabric beside its Himbächel chip database."""

import json
from collections.abc import Mapping
from hashlib import sha256

from fabulous.custom_exception import PluginError
from fabulous.fabric_cad.gen_bitstream_spec import generate_bitstream_spec
from fabulous.fabric_definition.fabric import Fabric

from .database import FabulousChip

_FILE_VERSION = 1
_LOGIC_CELL = "FABULOUS_LC"


def _bits(settings: Mapping[int, str]) -> str:
    """List the bits of a feature, with `!` before each bit that it clears."""
    return " ".join(
        str(number) if value == "1" else f"!{number}"
        for number, value in settings.items()
    )


def _logic_cell_lut(name: str, features: Mapping[str, str]) -> dict[str, object]:
    """Describe the LUT of a logic cell, whose `INIT` has one bit for each entry."""
    init = f"{name}.INIT"
    entries = sum(feature.partition("[")[0] == init for feature in features)
    inputs = [f"I{index}" for index in range(entries.bit_length() - 1)]
    return {
        "name": "LUT",
        "init": init,
        "outputs": [{"name": "O", "inputs": inputs, "first_bit": 0}],
    }


def fasm_names_file(chip_data: bytes, *, chip: FabulousChip, fabric: Fabric) -> str:
    """Return the names file of a chip database, for `eisenjoch-fasm-names`."""
    specification = generate_bitstream_spec(fabric)["TileSpecs"]
    strings = list(chip.strs.strs)
    tile_types: dict[str, dict[str, dict]] = {}
    for y in range(chip.height):
        for x in range(chip.width):
            tile = f"X{x}Y{y}"
            tile_type = chip.tile_type_at(x, y)
            type_name = strings[tile_type.type_name.index]
            features = {
                feature: _bits(settings)
                for feature, settings in specification.get(tile, {}).items()
            }
            if type_name not in tile_types:
                logic_cells = [
                    strings[bel.name.index]
                    for bel in tile_type.bels
                    if strings[bel.bel_type.index] == _LOGIC_CELL
                ]
                tile_types[type_name] = {
                    "features": features,
                    "luts": {
                        name: [_logic_cell_lut(name, features)] for name in logic_cells
                    },
                }
            elif tile_types[type_name]["features"] != features:
                raise PluginError(
                    f"{tile} and another {type_name} tile differ in configuration bits."
                )
    names = {
        "version": _FILE_VERSION,
        "chipdb_sha256": sha256(chip_data).hexdigest(),
        "known_ids": strings[1 : chip.strs.known_id_count],
        "parts": [fabric.name],
        "tile_name": "X{x}Y{y}",
        "site_name": "{tile}.{site}",
        "pip_feature": "{source}.{destination}",
        "tile_types": tile_types,
    }
    return json.dumps(names, indent=1) + "\n"
