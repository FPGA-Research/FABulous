"""Switch matrix construct for the FABulous fabric model.

A tile's switch matrix is the programmable interconnect: which sources may drive
each destination inside the tile. The connectivity is declared in the tile's
matrix file (a `.csv` adjacency matrix or a `.list` of pairs) and read **once**
into this dataclass in canonical port/BEL order. RTL generation
lives in `fabulous.fabric_generator.gen_fabric.gen_switchmatrix`.
"""

import re
from collections import Counter
from dataclasses import dataclass
from itertools import chain
from pathlib import Path
from typing import Self

from loguru import logger

from fabulous.custom_exception import (
    InvalidFileTypeError,
    InvalidSwitchMatrixDefinitionError,
)
from fabulous.fabric_definition.bel import Bel
from fabulous.fabric_definition.define import Direction, ExpandMode
from fabulous.fabric_definition.port import TilePort


def switch_matrix_signal_order(
    ports: list[TilePort], bels: list[Bel]
) -> tuple[list[str], list[str]]:
    """Return the canonical `(sources, dests)` signal order for a switch matrix.

    This is the ordering the switch matrix uses for its mux outputs (sources)
    and mux inputs (dests): non-JUMP wire signals first (in tile port order),
    then BEL signals, then JUMP wire signals, each de-duplicated first-seen. It
    depends only on the tile's ports and BELs, so a `.list` matrix can be read
    straight into this canonical order without a CSV round trip.

    Parameters
    ----------
    ports : list[TilePort]
        The tile's ports (`tile.ports_info`).
    bels : list[Bel]
        The tile's BELs (`tile.bels`).

    Returns
    -------
    tuple[list[str], list[str]]
        `(sources, dests)` - the ordered, de-duplicated mux-output and
        mux-input signal names.
    """
    regular_in: list[str] = []
    regular_out: list[str] = []
    jump_in: list[str] = []
    jump_out: list[str] = []
    for port in ports:
        port_inputs, port_outputs = port.expand_port_info(ExpandMode.AUTO_SWITCH_MATRIX)
        target_in, target_out = (
            (jump_in, jump_out)
            if port.wire_direction == Direction.JUMP
            else (regular_in, regular_out)
        )
        target_in += port_inputs
        target_out += port_outputs
    bel_in = [p.name for bel in bels for p in bel.input_ports]
    bel_out = [
        p.name for bel in bels for p in bel.output_ports + bel.external_output_ports
    ]
    return (
        list(dict.fromkeys(regular_in + bel_in + jump_in)),
        list(dict.fromkeys(regular_out + bel_out + jump_out)),
    )


@dataclass(frozen=True)
class SwitchMatrix:
    """Encapsulates a tile's switch matrix: source file and connectivity.

    Read once and immutable: the connectivity is fixed at construction, so the
    same object can be safely shared or deep-copied across fabric-grid placements.

    Attributes
    ----------
    matrix_file : Path
        Source file for the switch matrix (`.csv`, `.list`, or hand-written
        HDL).
    connections : dict[str, list[str]]
        Mux output port -> list of mux input signals. Empty for hand-written HDL.
    preserve_list_order : bool
        Whether the mux-input order is significant (MSB-first `.list` order)
        rather than the canonical dest-column order. Recorded once at read time
        and reused when exporting so a round trip is faithful. Default False.
    hdl_config_bits : int | None
        Config-bit count declared by a hand-written HDL matrix. None for parsed
        matrices, whose `no_config_bits` is derived from `connections` instead.
    """

    matrix_file: Path
    connections: dict[str, list[str]]
    preserve_list_order: bool = False
    hdl_config_bits: int | None = None

    @property
    def no_config_bits(self) -> int:
        """Number of configuration bits required by this switch matrix.

        Derived on demand from `connections` (so it tracks any change to them);
        a hand-written HDL matrix has no parsed connections and instead reports
        the count declared in its header (`hdl_config_bits`).

        Returns
        -------
        int
            Total select bits across all muxes; one with fewer than two inputs
            needs none.
        """
        if self.hdl_config_bits is not None:
            return self.hdl_config_bits
        return sum(
            (len(sources) - 1).bit_length()
            for sources in self.connections.values()
            if len(sources) >= 2
        )

    @classmethod
    def from_file(
        cls,
        path: Path,
        tile_name: str,
        ports: list[TilePort] | None = None,
        bels: list[Bel] | None = None,
        preserve_list_order: bool = False,
    ) -> Self:
        """Construct a SwitchMatrix by parsing the given source file.

        The matrix is read once into its canonical form. A `.csv` is already
        canonical (its authored row/column order is kept). A `.list` is read
        into the canonical port/BEL signal order when `ports` is supplied,
        matching what the old bootstrap-CSV pipeline produced; without `ports`
        it falls back to raw `.list` order (connectivity only, order not
        canonical). When `ports` is supplied every connection is validated
        against the tile's signals (both `.csv` and `.list`); without it no
        validation is possible. Hand-written HDL (`.v`/`.sv`/`.vhdl`/
        `.vhd`) is an escape hatch: only its `NumberOfConfigBits` is read
        and connectivity is left empty.

        Parameters
        ----------
        path : Path
            Path to the switch matrix file. Supported extensions: `.csv`,
            `.list`, `.v`, `.sv`, `.vhdl`, `.vhd`.
        tile_name : str
            Tile name, used only in the hand-written-HDL warning message.
        ports : list[TilePort] | None
            Tile ports, required to canonicalise a `.list` matrix.
        bels : list[Bel] | None
            Tile BELs, used to canonicalise a `.list` matrix.
        preserve_list_order : bool
            When True, a `.list`'s mux inputs keep the file order (reversed,
            MSB-first) instead of the canonical dest-column order. Defaults to
            False.

        Returns
        -------
        Self
            Fully initialised switch matrix instance.

        Raises
        ------
        InvalidFileTypeError
            If the file extension is not recognised.
        """
        # Local import keeps fabric_definition free of a module-level dependency
        # on fabric_generator (the same layering pattern Tile uses for its GDS
        # import); the parser itself only depends on custom_exception.
        from fabulous.fabric_generator.parser.parse_switchmatrix import (
            parse_list,
            parse_matrix,
        )

        match path.suffix:
            case ".csv":
                connections = parse_matrix(path, preserve_list_order)
                if ports is not None:
                    sources, dests = switch_matrix_signal_order(ports, bels or [])
                    cls._check_signals(connections, sources, dests, path.name)
            case ".list":
                if ports is not None:
                    connections = cls._canonical_list_connections(
                        parse_list(path, "pair"),
                        path.name,
                        ports,
                        bels or [],
                        preserve_list_order,
                    )
                else:
                    # No tile context to canonicalise against, so honour the
                    # file order; preserve keeps it MSB-first (reversed), the
                    # same convention _canonical_list_connections applies.
                    connections = parse_list(path, "source")
                    if preserve_list_order:
                        connections = {
                            k: list(reversed(v)) for k, v in connections.items()
                        }
            case ".v" | ".sv" | ".vhdl" | ".vhd":
                logger.warning(
                    f"Switch matrix for tile {tile_name!r} is read from HDL "
                    f"{path.name}: only NumberOfConfigBits is extracted - the "
                    "connectivity is NOT parsed. This tile therefore contributes "
                    "no tile-internal pips to the nextpnr model and no switch-"
                    "matrix bit mapping to the bitstream (its config bits are "
                    "still reserved). nextpnr cannot route through it; you are "
                    "responsible for ensuring the HDL matches the fabric's ports."
                )
                return cls(
                    matrix_file=path,
                    connections={},
                    preserve_list_order=preserve_list_order,
                    hdl_config_bits=cls._extract_config_bits_from_hdl(path),
                )
            case _:
                raise InvalidFileTypeError(
                    f"Unrecognised switch matrix file extension: {path.suffix}"
                )
        return cls(
            matrix_file=path,
            connections=connections,
            preserve_list_order=preserve_list_order,
        )

    @classmethod
    def _canonical_list_connections(
        cls,
        pairs: list[tuple[str, str]],
        filename: str,
        ports: list[TilePort],
        bels: list[Bel],
        preserve_list_order: bool,
    ) -> dict[str, list[str]]:
        """Read `.list` pairs into canonical `{mux_output: [mux_inputs]}` order."""
        raw: dict[str, list[str]] = {}
        for source, sink in pairs:
            raw.setdefault(source, []).append(sink)

        sources, dests = switch_matrix_signal_order(ports, bels)
        dest_index = {d: i for i, d in enumerate(dests)}
        cls._check_signals(raw, sources, dests, filename)
        # Unconnected outputs keep an empty entry so generation's
        # "not connected to anything" check still fires.
        return {
            source: (
                list(reversed(raw.get(source, [])))
                if preserve_list_order
                else sorted(raw.get(source, []), key=dest_index.__getitem__)
            )
            for source in sources
        }

    @staticmethod
    def _check_signals(
        connections: dict[str, list[str]],
        sources: list[str],
        dests: list[str],
        filename: str,
    ) -> None:
        """Raise if a connection names a signal the tile does not have.

        Parameters
        ----------
        connections : dict[str, list[str]]
            Mux output -> mux inputs to validate.
        sources : list[str]
            Valid mux-output (source) signals of the tile.
        dests : list[str]
            Valid mux-input (dest) signals of the tile.
        filename : str
            Matrix file name, used in the error message.

        Raises
        ------
        InvalidSwitchMatrixDefinitionError
            If any mux output or input is not a signal of the tile.
        """
        source_set, dest_set = set(sources), set(dests)
        for mux_out, mux_ins in connections.items():
            if mux_out not in source_set:
                raise InvalidSwitchMatrixDefinitionError(
                    f"Switch matrix output {mux_out!r} in {filename} is not a "
                    "signal of the tile"
                )
            for mux_in in mux_ins:
                if mux_in not in dest_set:
                    raise InvalidSwitchMatrixDefinitionError(
                        f"Switch matrix input {mux_in!r} (driving {mux_out!r}) in "
                        f"{filename} is not a signal of the tile"
                    )

    def to_csv_file(self, path: Path, tile_name: str) -> None:
        """Write the switch matrix connections to a `.csv` file.

        The file is written in the format consumed by `parse_matrix`:
        the header row contains mux-input signal names (column headers),
        each data row is `mux_output_port, v0, v1, ...`, and comment
        annotations (`#,count`) are appended for human readability. Each
        mux input is encoded with a 1-based descending index (not a bare
        `1`) so `parse_matrix` recovers the exact per-mux order regardless of
        the column arrangement, making a `.list` -> `.csv` -> `.list` round
        trip order-faithful.

        Parameters
        ----------
        path : Path
            Destination `.csv` file. Created (or overwritten) by this call.
        tile_name : str
            Tile name written to the top-left cell of the CSV header.

        Raises
        ------
        InvalidSwitchMatrixDefinitionError
            If a mux repeats an input, which a `.csv` matrix cannot encode.
        """
        for mux_output, mux_inputs in self.connections.items():
            if len(set(mux_inputs)) != len(mux_inputs):
                raise InvalidSwitchMatrixDefinitionError(
                    f"Switch matrix output {mux_output!r} repeats an input, and a "
                    ".csv matrix has one cell per input. Keep the .list file."
                )
        column_counts = Counter(chain.from_iterable(self.connections.values()))
        with path.open("w") as f:
            f.write(f"{tile_name},{','.join(column_counts)}\n")
            for dest, signals in self.connections.items():
                weights = {
                    signal: weight for weight, signal in enumerate(reversed(signals), 1)
                }
                cells = ",".join(
                    str(weights.get(signal, 0)) for signal in column_counts
                )
                f.write(f"{dest},{cells},#,{len(signals)}\n")
            f.write(f"#,{','.join(map(str, column_counts.values()))}")

    def to_list_file(self, path: Path) -> None:
        """Write the switch matrix connections to a `.list` file.

        One line per mux output in the compact form
        `{N}mux_output,[input0|input1|...]` where `N` is the number of mux
        inputs. The `{N}` multiplier repeats the output so `parse_list`
        pairs it with each bracketed input. Outputs with no inputs are omitted.

        The inputs are always written reversed (MSB-first), independent of
        `preserve_list_order` - the file always encodes the full order, and the
        reader decides how to interpret it: a `preserve_list_order` read
        recovers this exact order, while a plain read re-derives it from the
        tile's ports.

        Parameters
        ----------
        path : Path
            Destination `.list` file. Created (or overwritten) by this call.
        """
        with path.open("w") as f:
            for mux_output, mux_inputs in self.connections.items():
                if not mux_inputs:
                    continue
                inputs = mux_inputs[::-1]
                f.write(f"{{{len(mux_inputs)}}}{mux_output},[{'|'.join(inputs)}]\n")

    @staticmethod
    def _extract_config_bits_from_hdl(path: Path) -> int:
        """Read `NumberOfConfigBits` out of a hand-written HDL matrix.

        Parameters
        ----------
        path : Path
            The `.v`/`.sv`/`.vhdl`/`.vhd` switch matrix file.

        Returns
        -------
        int
            The declared config-bit count.

        Raises
        ------
        InvalidSwitchMatrixDefinitionError
            If the file has no `NumberOfConfigBits: N` header.
        """
        content = path.read_text(encoding="utf-8")
        if m := re.search(r"NumberOfConfigBits:\s*(\d+)", content):
            return int(m.group(1))
        raise InvalidSwitchMatrixDefinitionError(
            f"{path} has no `NumberOfConfigBits: N` header. Add one, with 0 if "
            "the matrix has no configuration bits."
        )
