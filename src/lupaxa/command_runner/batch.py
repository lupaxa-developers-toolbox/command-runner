"""Sequential and parallel command batches."""

from __future__ import annotations

import os
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime

from lupaxa.command_runner.config import RunnerConfig
from lupaxa.command_runner.exceptions import CommandConfigurationError, CommandExecutionError, CommandRunnerError
from lupaxa.command_runner.execute import execute
from lupaxa.command_runner.redaction import redact_command
from lupaxa.command_runner.result import CommandResult, make_result, maybe_raise
from lupaxa.command_runner.status import CommandStatus
from lupaxa.command_runner.support import CancelGroup, normalize_command, prepare_env

_STOP = frozenset({CommandStatus.FAILED, CommandStatus.TIMEOUT, CommandStatus.NOT_FOUND, CommandStatus.PERMISSION_DENIED, CommandStatus.CANCELLED, CommandStatus.ERROR})


def run_many(commands: Sequence[Sequence[str] | str], config: RunnerConfig, *, stop_on_failure: bool = True) -> tuple[CommandResult, ...]:
    """Run commands in order.

    When ``stop_on_failure`` is true, a failed command ends the batch. A dry
    run does not count as a failure. When ``config.check`` is true, the first
    operational failure raises and later commands do not run.
    """
    results: list[CommandResult] = []
    for command in commands:
        result = execute(command, config)
        results.append(result)
        if stop_on_failure and result.status in _STOP:
            break
    return tuple(results)


def run_parallel(commands: Sequence[Sequence[str] | str], config: RunnerConfig, *, max_workers: int | None = None, fail_fast: bool = False) -> tuple[CommandResult, ...]:
    """Run commands concurrently and return results in the original order.

    ``fail_fast`` cancels commands that have not started and terminates
    commands that are already running. Their results use
    ``CommandStatus.CANCELLED``. When ``config.check`` is true, the first
    operational failure raises after the other commands have been cancelled
    or have finished. Cancelled siblings do not hide that failure.
    """
    if not commands:
        return ()
    workers = _workers(max_workers, len(commands))
    group = CancelGroup()
    quiet = replace(config, check=False)
    results: list[CommandResult | None] = [None] * len(commands)

    def one(index: int, command: Sequence[str] | str) -> None:
        if group.cancelled.is_set():
            results[index] = _cancelled(command, config)
            return
        try:
            result = execute(command, quiet, group=group)
        except CommandRunnerError as exc:
            if exc.result is not None:
                results[index] = exc.result
            if fail_fast:
                group.cancel(config.termination_grace)
            raise
        results[index] = result
        if fail_fast and result.status in _STOP:
            group.cancel(config.termination_grace)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(one, index, command) for index, command in enumerate(commands)]
        try:
            for future in futures:
                future.result()
        except Exception:
            group.cancel(config.termination_grace)
            raise
    ordered = tuple(_present(results))
    if config.check:
        primary = next((result for result in ordered if result.status in _STOP and result.status is not CommandStatus.CANCELLED), None)
        if primary is None:
            primary = next((result for result in ordered if result.status is CommandStatus.CANCELLED), None)
        if primary is not None:
            maybe_raise(primary, True)
    return ordered


def _workers(max_workers: int | None, count: int) -> int:
    if max_workers is None:
        return max(1, min(32, count, (os.cpu_count() or 1) + 4))
    if isinstance(max_workers, bool) or not isinstance(max_workers, int) or max_workers < 1:
        raise CommandConfigurationError("max_workers must be an integer >= 1")
    return max_workers


def _present(results: list[CommandResult | None]) -> list[CommandResult]:
    if any(result is None for result in results):
        raise CommandExecutionError("a parallel command did not produce a result")
    return [result for result in results if result is not None]


def _cancelled(command: Sequence[str] | str, config: RunnerConfig) -> CommandResult:
    normalized = normalize_command(command, shell=config.shell)
    _, policy = prepare_env(config.inherit_env, config.env, config.redact)
    now = datetime.now(UTC)
    return make_result(command=redact_command(normalized, policy), status=CommandStatus.CANCELLED, redaction=policy, started_at=now, finished_at=now, cwd=config.cwd, attempts=0)
