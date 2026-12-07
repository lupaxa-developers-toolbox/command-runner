"""Run external commands and return structured results.

The PyPI distribution name is ``lupaxa-command-runner``. Import this package
as ``lupaxa.command_runner``. There are no runtime dependencies.

Shell execution is off unless the caller passes ``shell=True``. Redaction
does not hide command-line arguments from operating-system process inspection.
"""

from __future__ import annotations

from lupaxa.command_runner.backend import CommandBackend, SubprocessBackend
from lupaxa.command_runner.config import RunnerConfig
from lupaxa.command_runner.discover import exists, require, which
from lupaxa.command_runner.exceptions import (
    CommandCallbackError,
    CommandCancelledError,
    CommandConfigurationError,
    CommandExecutionError,
    CommandFailedError,
    CommandNotFoundError,
    CommandPermissionError,
    CommandRunnerError,
    CommandTimeoutError,
    InvalidCommandError,
    InvalidEnvironmentError,
    InvalidWorkingDirectoryError,
)
from lupaxa.command_runner.handle import CommandHandle
from lupaxa.command_runner.history import append_history, read_history
from lupaxa.command_runner.hooks import ExecutionHooks
from lupaxa.command_runner.integrate import format_resources, format_rss, format_status
from lupaxa.command_runner.metrics import ExecutionMetrics, MetricsSnapshot
from lupaxa.command_runner.redaction import RedactionPolicy, format_command
from lupaxa.command_runner.resources import ResourceUsage
from lupaxa.command_runner.result import CommandResult
from lupaxa.command_runner.retry import RetryPolicy
from lupaxa.command_runner.runner import CommandRunner, run, run_async, run_many, run_parallel, run_pipeline, start
from lupaxa.command_runner.settings import load_config
from lupaxa.command_runner.status import CommandStatus, OutputMode
from lupaxa.command_runner.version import __version__, get_version

__all__ = [
    "CommandBackend",
    "CommandCallbackError",
    "CommandCancelledError",
    "CommandConfigurationError",
    "CommandExecutionError",
    "CommandFailedError",
    "CommandHandle",
    "CommandNotFoundError",
    "CommandPermissionError",
    "CommandResult",
    "CommandRunner",
    "CommandRunnerError",
    "CommandStatus",
    "CommandTimeoutError",
    "ExecutionHooks",
    "ExecutionMetrics",
    "InvalidCommandError",
    "InvalidEnvironmentError",
    "InvalidWorkingDirectoryError",
    "MetricsSnapshot",
    "OutputMode",
    "RedactionPolicy",
    "ResourceUsage",
    "RetryPolicy",
    "RunnerConfig",
    "SubprocessBackend",
    "__version__",
    "append_history",
    "exists",
    "format_command",
    "format_resources",
    "format_rss",
    "format_status",
    "get_version",
    "load_config",
    "read_history",
    "require",
    "run",
    "run_async",
    "run_many",
    "run_parallel",
    "run_pipeline",
    "start",
    "which",
]
