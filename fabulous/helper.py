"""Helpers shared by the fabric definition, geometry and REPL packages."""

import csv
from _csv import Writer
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def open_csv_writer(path: Path) -> Generator[Writer]:
    """Open `path` for writing as UTF-8 CSV with LF line endings.

    Parameters
    ----------
    path : Path
        The file to create or overwrite.

    Yields
    ------
    Writer
        The CSV writer, valid until the context exits.
    """
    with path.open("w", encoding="utf-8", newline="") as file:
        yield csv.writer(file, lineterminator="\n")  # noqa: TID251
