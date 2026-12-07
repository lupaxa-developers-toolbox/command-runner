"""Public execution functions and the reusable runner."""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping, Sequence
from os import PathLike
from typing import BinaryIO, TextIO, TypeVar, cast

from lupaxa.command_runner.async_execute import execute_async
from lupaxa.command_runner.backend import CommandBackend
from lupaxa.command_runner.batch import run_many as run_many_commands
from lupaxa.command_runner.batch import run_parallel as run_parallel_commands
from lupaxa.command_runner.config import RunnerConfig, build_config
from lupaxa.command_runner.exceptions import CommandConfigurationError
from lupaxa.command_runner.execute import execute
from lupaxa.command_runner.handle import CommandHandle
from lupaxa.command_runner.hooks import ExecutionHooks
from lupaxa.command_runner.metrics import ExecutionMetrics
from lupaxa.command_runner.pipeline import run_pipeline as run_pipeline_commands
from lupaxa.command_runner.redaction import RedactionPolicy
from lupaxa.command_runner.result import CommandResult
from lupaxa.command_runner.retry import RetryPolicy
from lupaxa.command_runner.status import OutputMode


class _Unset:
    """Marks a runner argument the caller did not pass."""


_UNSET = _Unset()


class CommandRunner:
    """Reusable command settings.

    A value passed to a method replaces the instance value. An omitted
    argument keeps the instance value. The instance value starts from the
    library default. The stored config is frozen and is not mutated while a
    command runs.
    """

    def __init__(
        self,
        *,
        cwd: str | PathLike[str] | None = None,
        env: Mapping[str, str | None] | None = None,
        inherit_env: bool = True,
        timeout: float | None = None,
        termination_grace: float = 2.0,
        check: bool = False,
        shell: bool = False,
        dry_run: bool = False,
        output_mode: OutputMode | str = OutputMode.CAPTURE,
        input: str | bytes | BinaryIO | TextIO | None = None,
        encoding: str = "utf-8",
        errors: str = "replace",
        text: bool = True,
        success_codes: Sequence[int] = (0,),
        retry: RetryPolicy | None = None,
        redact: RedactionPolicy | None = None,
        redact_values: Sequence[str] = (),
        max_output_bytes: int | None = None,
        stdout_callback: Callable[..., None] | None = None,
        stderr_callback: Callable[..., None] | None = None,
        logger: logging.Logger | None = None,
        log_output: bool = False,
        hooks: ExecutionHooks | None = None,
        backend: CommandBackend | None = None,
        metrics: ExecutionMetrics | None = None,
        history_path: str | PathLike[str] | None = None,
    ) -> None:
        self._config = build_config(
            cwd=cwd,
            env=env,
            inherit_env=inherit_env,
            timeout=timeout,
            termination_grace=termination_grace,
            check=check,
            shell=shell,
            dry_run=dry_run,
            output_mode=output_mode,
            stdin_data=input,
            encoding=encoding,
            errors=errors,
            text=text,
            success_codes=success_codes,
            retry=retry,
            redact=redact,
            redact_values=redact_values,
            max_output_bytes=max_output_bytes,
            stdout_callback=stdout_callback,
            stderr_callback=stderr_callback,
            logger=logger,
            log_output=log_output,
            hooks=hooks,
            backend=backend,
            metrics=metrics if metrics is not None else ExecutionMetrics(),
            history_path=history_path,
        )

    @property
    def config(self) -> RunnerConfig:
        """Return the frozen instance settings."""
        return self._config

    @property
    def metrics(self) -> ExecutionMetrics:
        """Return the collector created with this runner."""
        if self._config.metrics is None:
            raise CommandConfigurationError("this runner has no metrics collector")
        return self._config.metrics

    def run(
        self,
        command: Sequence[str] | str,
        *,
        cwd: str | PathLike[str] | None | _Unset = _UNSET,
        env: Mapping[str, str | None] | None | _Unset = _UNSET,
        inherit_env: bool | _Unset = _UNSET,
        timeout: float | None | _Unset = _UNSET,
        termination_grace: float | _Unset = _UNSET,
        check: bool | _Unset = _UNSET,
        shell: bool | _Unset = _UNSET,
        dry_run: bool | _Unset = _UNSET,
        output_mode: OutputMode | str | _Unset = _UNSET,
        input: str | bytes | BinaryIO | TextIO | None | _Unset = _UNSET,
        encoding: str | _Unset = _UNSET,
        errors: str | _Unset = _UNSET,
        text: bool | _Unset = _UNSET,
        success_codes: Sequence[int] | _Unset = _UNSET,
        retry: RetryPolicy | None | _Unset = _UNSET,
        redact: RedactionPolicy | None | _Unset = _UNSET,
        redact_values: Sequence[str] | _Unset = _UNSET,
        max_output_bytes: int | None | _Unset = _UNSET,
        stdout_callback: Callable[..., None] | None | _Unset = _UNSET,
        stderr_callback: Callable[..., None] | None | _Unset = _UNSET,
        logger: logging.Logger | None | _Unset = _UNSET,
        log_output: bool | _Unset = _UNSET,
        hooks: ExecutionHooks | None | _Unset = _UNSET,
        backend: CommandBackend | None | _Unset = _UNSET,
        metrics: ExecutionMetrics | None | _Unset = _UNSET,
        history_path: str | PathLike[str] | None | _Unset = _UNSET,
    ) -> CommandResult:
        """Run one command with this runner's settings."""
        resolved = self._resolve(
            cwd=cwd,
            env=env,
            inherit_env=inherit_env,
            timeout=timeout,
            termination_grace=termination_grace,
            check=check,
            shell=shell,
            dry_run=dry_run,
            output_mode=output_mode,
            input=input,
            encoding=encoding,
            errors=errors,
            text=text,
            success_codes=success_codes,
            retry=retry,
            redact=redact,
            redact_values=redact_values,
            max_output_bytes=max_output_bytes,
            stdout_callback=stdout_callback,
            stderr_callback=stderr_callback,
            logger=logger,
            log_output=log_output,
            hooks=hooks,
            backend=backend,
            metrics=metrics,
            history_path=history_path,
        )
        return execute(command, resolved)

    async def run_async(self, command: Sequence[str] | str, **kwargs: object) -> CommandResult:
        """Run one command asynchronously. See ``run`` for the keyword arguments."""
        return await execute_async(command, self._resolve(**kwargs))

    def run_many(self, commands: Sequence[Sequence[str] | str], *, stop_on_failure: bool = True, **kwargs: object) -> tuple[CommandResult, ...]:
        """Run commands in order. See ``run_many`` in the package namespace."""
        return run_many_commands(commands, self._resolve(**kwargs), stop_on_failure=stop_on_failure)

    def run_parallel(self, commands: Sequence[Sequence[str] | str], *, max_workers: int | None = None, fail_fast: bool = False, **kwargs: object) -> tuple[CommandResult, ...]:
        """Run commands concurrently. Already-running commands are terminated when ``fail_fast`` is true."""
        return run_parallel_commands(commands, self._resolve(**kwargs), max_workers=max_workers, fail_fast=fail_fast)

    def start(self, command: Sequence[str] | str, **kwargs: object) -> CommandHandle:
        """Start one command in the background. Keywords match ``run``."""
        return CommandHandle(command, self._resolve(**kwargs))

    def run_pipeline(self, commands: Sequence[Sequence[str] | str], *, stop_on_failure: bool = True, **kwargs: object) -> tuple[CommandResult, ...]:
        """Feed each command's captured output into the next command."""
        return run_pipeline_commands(commands, self._resolve(**kwargs), stop_on_failure=stop_on_failure)

    def _resolve(self, **kwargs: object) -> RunnerConfig:
        current = self._config
        selected = {key: value for key, value in kwargs.items() if value is not _UNSET}
        if not selected:
            return current
        redact = cast(RedactionPolicy | None, selected.get("redact", current.redact))
        values = cast(Sequence[str], selected.get("redact_values", ()))
        return build_config(
            cwd=_pick(selected, "cwd", current.cwd),
            env=_pick(selected, "env", current.env),
            inherit_env=_pick(selected, "inherit_env", current.inherit_env),
            timeout=_pick(selected, "timeout", current.timeout),
            termination_grace=_pick(selected, "termination_grace", current.termination_grace),
            check=_pick(selected, "check", current.check),
            shell=_pick(selected, "shell", current.shell),
            dry_run=_pick(selected, "dry_run", current.dry_run),
            output_mode=_pick(selected, "output_mode", current.output_mode),
            stdin_data=_pick(selected, "input", current.stdin_data),
            encoding=_pick(selected, "encoding", current.encoding),
            errors=_pick(selected, "errors", current.errors),
            text=_pick(selected, "text", current.text),
            success_codes=_pick(selected, "success_codes", current.success_codes),
            retry=_pick(selected, "retry", current.retry),
            redact=redact,
            redact_values=values,
            max_output_bytes=_pick(selected, "max_output_bytes", current.max_output_bytes),
            stdout_callback=_pick(selected, "stdout_callback", current.stdout_callback),
            stderr_callback=_pick(selected, "stderr_callback", current.stderr_callback),
            logger=_pick(selected, "logger", current.logger),
            log_output=_pick(selected, "log_output", current.log_output),
            hooks=_pick(selected, "hooks", current.hooks),
            backend=_pick(selected, "backend", current.backend),
            metrics=_pick(selected, "metrics", current.metrics),
            history_path=_pick(selected, "history_path", current.history_path),
        )


def run(
    command: Sequence[str] | str,
    *,
    cwd: str | PathLike[str] | None = None,
    env: Mapping[str, str | None] | None = None,
    inherit_env: bool = True,
    timeout: float | None = None,
    termination_grace: float = 2.0,
    check: bool = False,
    shell: bool = False,
    dry_run: bool = False,
    output_mode: OutputMode | str = OutputMode.CAPTURE,
    input: str | bytes | BinaryIO | TextIO | None = None,
    encoding: str = "utf-8",
    errors: str = "replace",
    text: bool = True,
    success_codes: Sequence[int] = (0,),
    retry: RetryPolicy | None = None,
    redact: RedactionPolicy | None = None,
    redact_values: Sequence[str] = (),
    max_output_bytes: int | None = None,
    stdout_callback: Callable[..., None] | None = None,
    stderr_callback: Callable[..., None] | None = None,
    logger: logging.Logger | None = None,
    log_output: bool = False,
    hooks: ExecutionHooks | None = None,
    backend: CommandBackend | None = None,
    metrics: ExecutionMetrics | None = None,
    history_path: str | PathLike[str] | None = None,
) -> CommandResult:
    """Run an external command and return a structured result.

    Pass a sequence of strings. The first item is the executable. Shell
    execution is off unless ``shell=True``, and ``shell=True`` accepts only a
    string. Argument sequences are never joined into a shell command.

    ``format_command`` and redaction hide secrets from logs and serialised
    results. They do not remove those secrets from the process table.
    Commands built from untrusted input must stay as argument sequences with
    ``shell=False``.

    A dry run does not create a child process, does not invent an exit code,
    and is not reported as a success even when ``check`` is true.
    """
    config = build_config(
        cwd=cwd,
        env=env,
        inherit_env=inherit_env,
        timeout=timeout,
        termination_grace=termination_grace,
        check=check,
        shell=shell,
        dry_run=dry_run,
        output_mode=output_mode,
        stdin_data=input,
        encoding=encoding,
        errors=errors,
        text=text,
        success_codes=success_codes,
        retry=retry,
        redact=redact,
        redact_values=redact_values,
        max_output_bytes=max_output_bytes,
        stdout_callback=stdout_callback,
        stderr_callback=stderr_callback,
        logger=logger,
        log_output=log_output,
        hooks=hooks,
        backend=backend,
        metrics=metrics,
        history_path=history_path,
    )
    return execute(command, config)


async def run_async(command: Sequence[str] | str, **kwargs: object) -> CommandResult:
    """Run one command from asyncio. Keywords match ``run``."""
    config = _config_from_mapping(kwargs)
    return await execute_async(command, config)


def run_many(commands: Sequence[Sequence[str] | str], *, stop_on_failure: bool = True, **kwargs: object) -> tuple[CommandResult, ...]:
    """Run commands in order and return results in that order."""
    return run_many_commands(commands, _config_from_mapping(kwargs), stop_on_failure=stop_on_failure)


def run_parallel(commands: Sequence[Sequence[str] | str], *, max_workers: int | None = None, fail_fast: bool = False, **kwargs: object) -> tuple[CommandResult, ...]:
    """Run commands concurrently.

    Results stay in the original command order. With ``fail_fast``, commands
    that have not started are cancelled and commands that have already started
    are terminated.
    """
    return run_parallel_commands(commands, _config_from_mapping(kwargs), max_workers=max_workers, fail_fast=fail_fast)


def start(command: Sequence[str] | str, **kwargs: object) -> CommandHandle:
    """Start one command in the background. Keywords match ``run``."""
    return CommandHandle(command, _config_from_mapping(kwargs))


def run_pipeline(commands: Sequence[Sequence[str] | str], *, stop_on_failure: bool = True, **kwargs: object) -> tuple[CommandResult, ...]:
    """Feed each command's captured output into the next command. Keywords match ``run``."""
    return run_pipeline_commands(commands, _config_from_mapping(kwargs), stop_on_failure=stop_on_failure)


def _config_from_mapping(kwargs: Mapping[str, object]) -> RunnerConfig:
    if "input" in kwargs:
        copied = dict(kwargs)
        copied["stdin_data"] = copied.pop("input")
        return build_config(**copied)  # type: ignore[arg-type]
    return build_config(**kwargs)  # type: ignore[arg-type]


_T = TypeVar("_T")


def _pick(selected: Mapping[str, object], key: str, current: _T) -> _T:
    if key in selected:
        return cast(_T, selected[key])
    return current
