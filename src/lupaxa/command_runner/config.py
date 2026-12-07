"""Reusable execution settings.

Per-command values replace instance values. Omitted values keep the instance
value, which itself starts from the library defaults.
"""

from __future__ import annotations

import codecs
import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from os import PathLike
from pathlib import Path
from typing import Any, BinaryIO, TextIO, cast

from lupaxa.command_runner.backend import CommandBackend
from lupaxa.command_runner.exceptions import CommandConfigurationError
from lupaxa.command_runner.hooks import ExecutionHooks
from lupaxa.command_runner.metrics import ExecutionMetrics
from lupaxa.command_runner.redaction import RedactionPolicy, combine_policy
from lupaxa.command_runner.retry import RetryPolicy
from lupaxa.command_runner.status import OutputMode


@dataclass(frozen=True)
class RunnerConfig:
    """Settings for one runner or one command."""

    cwd: Path | None = None
    env: Mapping[str, str | None] | None = None
    inherit_env: bool = True
    timeout: float | None = None
    termination_grace: float = 2.0
    check: bool = False
    shell: bool = False
    dry_run: bool = False
    output_mode: OutputMode = OutputMode.CAPTURE
    stdin_data: str | bytes | BinaryIO | TextIO | None = None
    encoding: str = "utf-8"
    errors: str = "replace"
    text: bool = True
    success_codes: tuple[int, ...] = (0,)
    retry: RetryPolicy | None = None
    redact: RedactionPolicy | None = None
    max_output_bytes: int | None = None
    stdout_callback: Callable[..., None] | None = None
    stderr_callback: Callable[..., None] | None = None
    logger: logging.Logger | None = None
    log_output: bool = False
    hooks: ExecutionHooks | None = None
    backend: CommandBackend | None = None
    metrics: ExecutionMetrics | None = None
    history_path: Path | None = None

    def __post_init__(self) -> None:
        if self.env is not None:
            if not isinstance(self.env, Mapping):
                raise CommandConfigurationError("env must be a mapping")
            object.__setattr__(self, "env", dict(self.env))
        object.__setattr__(self, "timeout", _optional_number("timeout", self.timeout))
        object.__setattr__(self, "termination_grace", _required_number("termination_grace", self.termination_grace))
        object.__setattr__(self, "max_output_bytes", _optional_int("max_output_bytes", self.max_output_bytes))
        object.__setattr__(self, "success_codes", _exit_codes(self.success_codes))
        object.__setattr__(self, "output_mode", parse_output_mode(self.output_mode))
        _check_codec(self.encoding, self.errors)
        if self.output_mode in (OutputMode.INHERIT, OutputMode.DISCARD) and (self.stdout_callback is not None or self.stderr_callback is not None):
            raise CommandConfigurationError("callbacks require capture, stream, or callback output mode")
        if self.retry is not None and not isinstance(self.retry, RetryPolicy):
            raise CommandConfigurationError("retry must be a RetryPolicy")
        if self.redact is not None and not isinstance(self.redact, RedactionPolicy):
            raise CommandConfigurationError("redact must be a RedactionPolicy")
        if self.logger is not None and not isinstance(self.logger, logging.Logger):
            raise CommandConfigurationError("logger must be a logging.Logger")
        if self.hooks is not None and not isinstance(self.hooks, ExecutionHooks):
            raise CommandConfigurationError("hooks must be an ExecutionHooks")
        if self.backend is not None and not callable(getattr(self.backend, "spawn", None)):
            raise CommandConfigurationError("backend must provide spawn")
        if self.metrics is not None and not isinstance(self.metrics, ExecutionMetrics):
            raise CommandConfigurationError("metrics must be an ExecutionMetrics")
        if self.history_path is not None:
            object.__setattr__(self, "history_path", Path(self.history_path))

    def merged(self, updates: Mapping[str, object]) -> RunnerConfig:
        """Return a new config with ``updates`` applied. This config is unchanged."""
        if not updates:
            return self
        return replace(self, **cast(Any, dict(updates)))


def parse_output_mode(value: OutputMode | str) -> OutputMode:
    """Accept an ``OutputMode`` or its value or name."""
    if isinstance(value, OutputMode):
        return value
    if isinstance(value, str):
        key = value.strip().lower()
        for mode in OutputMode:
            if key in (mode.value, mode.name.lower()):
                return mode
    raise CommandConfigurationError(f"unknown output mode: {value!r}")


def build_config(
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
    stdin_data: str | bytes | BinaryIO | TextIO | None = None,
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
) -> RunnerConfig:
    """Validate caller settings and return a frozen config."""
    return RunnerConfig(
        cwd=None if cwd is None else Path(cwd),
        env=env,
        inherit_env=inherit_env,
        timeout=timeout,
        termination_grace=termination_grace,
        check=check,
        shell=shell,
        dry_run=dry_run,
        output_mode=parse_output_mode(output_mode),
        stdin_data=stdin_data,
        encoding=encoding,
        errors=errors,
        text=text,
        success_codes=tuple(success_codes),
        retry=retry,
        redact=combine_policy(redact, redact_values),
        max_output_bytes=max_output_bytes,
        stdout_callback=stdout_callback,
        stderr_callback=stderr_callback,
        logger=logger,
        log_output=log_output,
        hooks=hooks,
        backend=backend,
        metrics=metrics,
        history_path=None if history_path is None else Path(history_path),
    )


def _optional_number(label: str, value: float | None) -> float | None:
    if value is None:
        return None
    return _required_number(label, value)


def _required_number(label: str, value: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        raise CommandConfigurationError(f"{label} must be a number >= 0")
    return float(value)


def _optional_int(label: str, value: int | None) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise CommandConfigurationError(f"{label} must be an integer >= 0")
    return value


def _exit_codes(values: Sequence[int]) -> tuple[int, ...]:
    codes: list[int] = []
    for value in values:
        if isinstance(value, bool) or not isinstance(value, int):
            raise CommandConfigurationError("success_codes must be integers")
        codes.append(value)
    if not codes:
        raise CommandConfigurationError("success_codes must not be empty")
    return tuple(codes)


def _check_codec(encoding: str, errors: str) -> None:
    if not isinstance(encoding, str) or not isinstance(errors, str):
        raise CommandConfigurationError("encoding and errors must be strings")
    try:
        codecs.lookup(encoding)
    except LookupError as exc:
        raise CommandConfigurationError(f"unknown encoding: {encoding}") from exc
    try:
        codecs.lookup_error(errors)
    except LookupError as exc:
        raise CommandConfigurationError(f"unknown encoding error handler: {errors}") from exc
