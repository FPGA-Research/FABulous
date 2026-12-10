"""Built-in plugin registering the CSV fabric parser."""

from fabulous.fabric_generator.parser.parse_csv import parse_fabric_csv
from fabulous.plugins import hookimpl
from fabulous.plugins.types import ParserProvider


@hookimpl
def fabulous_register_parsers() -> list[ParserProvider]:
    """Register the built-in CSV fabric parser.

    Returns
    -------
    list[ParserProvider]
        A provider for the `.csv` fabric parser.
    """
    return [ParserProvider(suffix=".csv", parse=parse_fabric_csv, name="csv")]
