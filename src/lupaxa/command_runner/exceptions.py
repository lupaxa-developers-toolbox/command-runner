"""Library exceptions.

Configuration errors always propagate. Operational failures are raised only
when exception checking is enabled, and then they carry the command result
when one exists.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from lupaxa.command_runner.result import CommandResult


class CommandRunnerError(Exception):
    """Base type for every exception raised by Command Runner."""

    def __init__(self, message: str, *, result: CommandResult | None = None) -> None:
        super().__init__(message)
        self.result = result


class CommandExecutionError(CommandRunnerError):
    """A command failed to start, finish, or return an acceptable status."""


class CommandFailedError(CommandExecutionError):
    """A command finished with an exit code that was not accepted."""


class CommandTimeoutError(CommandExecutionError):
    """A command exceeded its execution timeout."""


class CommandNotFoundError(CommandExecutionError):
    """An executable could not be located or started."""


class CommandPermissionError(CommandExecutionError):
    """An executable could not be started because the operating system denied it."""


class CommandCancelledError(CommandExecutionError):
    """A command was cancelled before it finished."""


class CommandConfigurationError(CommandRunnerError):
    """The caller supplied settings the library cannot execute."""


class InvalidCommandError(CommandConfigurationError):
    """The command value is empty or not allowed for the selected shell mode."""


class InvalidWorkingDirectoryError(CommandConfigurationError):
    """The working directory does not exist or is not a directory."""


class InvalidEnvironmentError(CommandConfigurationError):
    """The environment mapping contains a key or value the library cannot apply."""


class CommandCallbackError(CommandRunnerError):
    """A caller-supplied callback raised an exception."""
