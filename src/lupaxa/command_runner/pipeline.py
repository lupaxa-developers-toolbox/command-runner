"""Run commands as a pipeline without invoking a shell.

Each stage is an argument sequence. The captured standard output of one
stage is the standard input of the next. Standard error stays with the
stage that produced it. A pipeline is not a shell pipeline: ``shell=True``
is rejected, and argument sequences are never joined.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from lupaxa.command_runner.config import RunnerConfig
from lupaxa.command_runner.exceptions import CommandConfigurationError
from lupaxa.command_runner.execute import execute
from lupaxa.command_runner.result import CommandResult
from lupaxa.command_runner.status import CommandStatus, OutputMode

_STOP = frozenset(
    {
        CommandStatus.FAILED,
        CommandStatus.TIMEOUT,
        CommandStatus.NOT_FOUND,
        CommandStatus.PERMISSION_DENIED,
        CommandStatus.CANCELLED,
        CommandStatus.ERROR,
    }
)


def run_pipeline(commands: Sequence[Sequence[str] | str], config: RunnerConfig, *, stop_on_failure: bool = True) -> tuple[CommandResult, ...]:
    """Run ``commands`` in order, feeding each captured stdout into the next stdin.

    Intermediate stages are captured so their output can be passed on. The
    last stage uses the caller's output mode. Each stage has its own timeout.
    A dry run records every stage and does not invent the data that would
    have flowed between them.
    """
    if config.shell:
        raise CommandConfigurationError("pipelines do not use the shell; pass each stage as an argument sequence")
    if not commands:
        raise CommandConfigurationError("pipeline has no commands")
    results: list[CommandResult] = []
    incoming = config.stdin_data
    for index, command in enumerate(commands):
        last = index == len(commands) - 1
        stage = replace(config, output_mode=config.output_mode if last else OutputMode.CAPTURE, stdin_data=incoming)
        result = execute(command, stage)
        results.append(result)
        if stop_on_failure and result.status in _STOP:
            break
        if not last:
            incoming = _payload(result, config)
    return tuple(results)


def _payload(result: CommandResult, config: RunnerConfig) -> str | bytes:
    if result.dry_run:
        return "" if config.text else b""
    if isinstance(result.stdout, str | bytes):
        return result.stdout
    raise CommandConfigurationError("pipeline stage produced no captured output")
