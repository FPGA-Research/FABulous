"""Custom exception classes for the FABulous framework.

This module defines all custom exceptions used throughout the FABulous framework for
better error handling and debugging. Each exception class is designed for specific error
scenarios that can occur during fabric generation, parsing, and configuration.
"""


class CommandError(Exception):
    """Exception raised for errors in the command execution."""


class EnvironmentNotSetError(Exception):
    """Exception raised when the environment is not set."""


class InvalidFileTypeError(Exception):
    """Exception raised for unsupported file types."""


class FabricParsingError(Exception):
    """Exception raised for errors in fabric parsing."""


class SpecMismatchError(Exception):
    """Exception raised when a required FASM file is missing."""


class InvalidPortTypeError(Exception):
    """Exception raised for invalid port types."""


class InvalidFabricDefinitionError(Exception):
    """Exception raised for invalid fabric definitions."""


class InvalidFabricParameterError(Exception):
    """Exception raised for invalid fabric parameters."""


class InvalidSwitchMatrixDefinitionError(Exception):
    """Exception raised for invalid matrix definitions."""


class InvalidListFileDefinitionError(Exception):
    """Exception raised for invalid list file formats."""


class InvalidTileDefinitionError(Exception):
    """Exception raised for invalid tile definitions."""


class InvalidSupertileDefinitionError(Exception):
    """Exception raised for invalid supertile definitions."""


class InvalidBelDefinitionError(Exception):
    """Exception raised for invalid BEL definitions."""


class PipelineCommandError(Exception):
    """Exception raised for errors in command line arguments."""


class InvalidStateError(Exception):
    """Exception raised for invalid state during fabric generation."""


class StaleIOPinConfigError(Exception):
    """Exception raised when a user-edited IO pin config predates a fabric change."""


class ProjectUpgradeError(Exception):
    """Exception raised when a project cannot be upgraded to the current layout."""


class UnsupportedToolVersionError(Exception):
    """Exception raised when an external tool is too old to be usable."""


class PluginError(RuntimeError):
    """Exception raised for plugin discovery, registration and registry conflicts."""
