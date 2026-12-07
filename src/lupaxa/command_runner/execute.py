"""Synchronous command execution."""

from __future__ import annotations

import codecs
import contextlib
import logging
import subprocess
import sys
import threading
import time
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import IO

from lupaxa.command_runner.backend import SubprocessBackend
from lupaxa.command_runner.config import RunnerConfig
from lupaxa.command_runner.exceptions import (
    CommandCallbackError,
    CommandCancelledError,
    CommandExecutionError,
    CommandFailedError,
    CommandNotFoundError,
    CommandPermissionError,
    CommandRunnerError,
    CommandTimeoutError,
)
from lupaxa.command_runner.history import append_history
from lupaxa.command_runner.hooks import call_hook
from lupaxa.command_runner.redaction import RedactionPolicy, redact_bytes, redact_command, redact_text
from lupaxa.command_runner.resources import ResourceUsage, poll_process
from lupaxa.command_runner.result import CommandResult, make_result, maybe_raise
from lupaxa.command_runner.retry import RetryPolicy, sleep_retry
from lupaxa.command_runner.status import CommandStatus, OutputMode
from lupaxa.command_runner.support import (
    CancelGroup,
    command_for_log,
    log_event,
    logger_for,
    normalize_command,
    prepare_env,
    process_group_options,
    resolve_cwd,
    store_limited,
    stream_destination,
    terminate_tree,
)


def execute(command: Sequence[str] | str, config: RunnerConfig, *, group: CancelGroup | None = None) -> CommandResult:
    """Run ``command`` once or according to ``config.retry``. Does not mutate ``config``."""
    if config.metrics is not None:
        config.metrics.record_start()
    try:
        result = _execute_retries(command, config, group=group)
    except CommandCallbackError as exc:
        if exc.result is not None:
            _bookkeep(config, exc.result)
        raise
    _bookkeep(config, result)
    if config.hooks is not None:
        call_hook(config.hooks.on_finish, result, label="finish", result=result)
    return maybe_raise(result, config.check)


def _execute_retries(command: Sequence[str] | str, config: RunnerConfig, *, group: CancelGroup | None) -> CommandResult:
    started = time.perf_counter()
    first_started = datetime.now(UTC)
    history: list[CommandResult] = []
    attempt = 0
    while True:
        attempt += 1
        retry_callback = False
        try:
            result = _run_once(command, config, group=group)
        except CommandCallbackError as exc:
            if not _exception_is_retryable(exc, config.retry, attempt):
                raise
            retry_callback = True
            result = exc.result if exc.result is not None else _empty_error(command, config)
        if not retry_callback and not _should_retry(result, config.retry, attempt):
            break
        assert config.retry is not None
        _notify_retry(config, attempt, result)
        sleep_retry(config.retry, attempt, None if group is None else group.cancelled)
        history.append(result)
    if history:
        finished = datetime.now(UTC)
        result = make_result(
            command=result.command,
            status=result.status,
            redaction=result.redaction,
            pid=result.pid,
            stdout=result.stdout,
            stderr=result.stderr,
            returncode=result.returncode,
            duration=time.perf_counter() - started,
            started_at=first_started,
            finished_at=finished,
            cwd=result.cwd,
            timed_out=result.timed_out,
            dry_run=result.dry_run,
            attempts=attempt,
            history=tuple(history),
            stdout_truncated=result.stdout_truncated,
            stderr_truncated=result.stderr_truncated,
            resources=result.resources,
        )
    return result


def _run_once(command: Sequence[str] | str, config: RunnerConfig, *, group: CancelGroup | None) -> CommandResult:
    normalized = normalize_command(command, shell=config.shell)
    cwd = resolve_cwd(config.cwd)
    child_env, policy = prepare_env(config.inherit_env, config.env, config.redact)
    redacted = redact_command_value(normalized, policy)
    logger = logger_for(config.logger)
    rendered = command_for_log(normalized, policy)
    if config.hooks is not None:
        call_hook(config.hooks.on_start, redacted, label="start", result=None)
    if config.dry_run:
        log_event(logger, logging.INFO, f"dry-run simulated command={rendered} cwd={cwd or ''}")
        now = datetime.now(UTC)
        return make_result(command=redacted, status=CommandStatus.DRY_RUN, redaction=policy, duration=0.0, started_at=now, finished_at=now, cwd=cwd, dry_run=True, attempts=0)
    if group is not None and group.cancelled.is_set():
        now = datetime.now(UTC)
        return make_result(command=redacted, status=CommandStatus.CANCELLED, redaction=policy, started_at=now, finished_at=now, cwd=cwd, attempts=1)
    launch = _launch(normalized, config, cwd, child_env, group)
    if isinstance(launch, CommandResult):
        return _stamp(launch, redacted, policy, cwd)
    proc, stdout_dest, stderr_dest = launch
    return _watch(proc, config, policy, redacted, cwd, logger, rendered, stdout_dest, stderr_dest, group)


def _launch(
    normalized: tuple[str, ...] | str,
    config: RunnerConfig,
    cwd: Path | None,
    child_env: dict[str, str] | None,
    group: CancelGroup | None,
) -> tuple[subprocess.Popen[bytes], int | None, int | None] | CommandResult:
    destination = stream_destination(config.output_mode)
    stdin_dest: int | None = subprocess.PIPE if config.stdin_data is not None else None
    start_new_session, creationflags = process_group_options()
    backend = config.backend if config.backend is not None else SubprocessBackend()
    try:
        proc = backend.spawn(
            normalized,
            cwd=None if cwd is None else str(cwd),
            env=child_env,
            stdin=stdin_dest,
            stdout=destination,
            stderr=destination,
            shell=config.shell,
            start_new_session=start_new_session,
            creationflags=creationflags,
        )
    except FileNotFoundError:
        return make_result(command=normalized, status=CommandStatus.NOT_FOUND, redaction=config.redact)
    except PermissionError:
        return make_result(command=normalized, status=CommandStatus.PERMISSION_DENIED, redaction=config.redact)
    except OSError:
        return make_result(command=normalized, status=CommandStatus.ERROR, redaction=config.redact)
    if group is not None:
        group.register(proc, config.termination_grace)
    return proc, destination, destination


def _watch(
    proc: subprocess.Popen[bytes],
    config: RunnerConfig,
    policy: RedactionPolicy | None,
    redacted: tuple[str, ...] | str,
    cwd: Path | None,
    logger: logging.Logger,
    rendered: str,
    stdout_dest: int | None,
    stderr_dest: int | None,
    group: CancelGroup | None,
) -> CommandResult:
    started_at = datetime.now(UTC)
    started = time.perf_counter()
    log_event(logger, logging.INFO, f"executing command={rendered} cwd={cwd or ''}")
    abort = threading.Event()
    callback_errors: list[BaseException] = []
    pumps = _start_pumps(proc, config, abort, callback_errors, stdout_dest, stderr_dest)
    stdin_thread = _start_stdin(proc, config)
    timed_out = False
    cancelled = False
    usage: ResourceUsage | None = None
    try:
        timed_out, cancelled, usage = _wait(proc, config, group, abort)
    finally:
        if proc.returncode is None:
            extra = terminate_tree(proc, config.termination_grace, session=True, logger=logger)
            if usage is None:
                usage = extra
        for pump in pumps:
            pump.join()
        if stdin_thread is not None:
            stdin_thread.join()
    duration = time.perf_counter() - started
    finished_at = datetime.now(UTC)
    stdout, stdout_truncated = _pump_output(pumps, "stdout", config)
    stderr, stderr_truncated = _pump_output(pumps, "stderr", config)
    killed_by_group = group is not None and group.cancelled.is_set() and proc.returncode not in config.success_codes
    status = _status(proc.returncode, config, timed_out=timed_out, cancelled=cancelled or killed_by_group)
    result = make_result(
        command=redacted,
        status=status,
        redaction=policy,
        pid=proc.pid,
        stdout=stdout,
        stderr=stderr,
        returncode=proc.returncode,
        duration=duration,
        started_at=started_at,
        finished_at=finished_at,
        cwd=cwd,
        timed_out=status is CommandStatus.TIMEOUT,
        stdout_truncated=stdout_truncated,
        stderr_truncated=stderr_truncated,
        resources=usage,
    )
    _log_finish(logger, config, policy, rendered, result)
    if timed_out and config.hooks is not None:
        call_hook(config.hooks.on_timeout, result, label="timeout", result=result)
    if callback_errors:
        raise CommandCallbackError("output callback failed", result=result) from callback_errors[0]
    return result


def _wait(proc: subprocess.Popen[bytes], config: RunnerConfig, group: CancelGroup | None, abort: threading.Event) -> tuple[bool, bool, ResourceUsage | None]:
    deadline = None if config.timeout is None else time.monotonic() + config.timeout
    usage: ResourceUsage | None = None
    while True:
        code, sample = poll_process(proc)
        if sample is not None:
            usage = sample
        if code is not None:
            return False, False, usage
        if abort.is_set() or (group is not None and group.cancelled.is_set()):
            extra = terminate_tree(proc, config.termination_grace, session=True, logger=logger_for(config.logger))
            return False, True, extra or usage
        if deadline is not None and time.monotonic() >= deadline:
            log_event(logger_for(config.logger), logging.WARNING, f"timeout pid={proc.pid}")
            extra = terminate_tree(proc, config.termination_grace, session=True, logger=logger_for(config.logger))
            return True, False, extra or usage
        remaining = None if deadline is None else deadline - time.monotonic()
        time.sleep(0.05 if remaining is None else max(0.0, min(0.05, remaining)))


def _bookkeep(config: RunnerConfig, result: CommandResult) -> None:
    if config.metrics is not None:
        config.metrics.record(result)
    if config.history_path is not None:
        append_history(config.history_path, result)


def _status(returncode: int | None, config: RunnerConfig, *, timed_out: bool, cancelled: bool) -> CommandStatus:
    if timed_out:
        return CommandStatus.TIMEOUT
    if cancelled and returncode not in config.success_codes:
        return CommandStatus.CANCELLED
    if returncode in config.success_codes:
        return CommandStatus.SUCCESS
    return CommandStatus.FAILED


def _start_pumps(
    proc: subprocess.Popen[bytes],
    config: RunnerConfig,
    abort: threading.Event,
    errors: list[BaseException],
    stdout_dest: int | None,
    stderr_dest: int | None,
) -> list[_Pump]:
    pumps: list[_Pump] = []
    if stdout_dest == subprocess.PIPE and proc.stdout is not None:
        pumps.append(_Pump(proc.stdout, config, sys_stream="stdout", callback=config.stdout_callback, abort=abort, errors=errors))
    if stderr_dest == subprocess.PIPE and proc.stderr is not None:
        pumps.append(_Pump(proc.stderr, config, sys_stream="stderr", callback=config.stderr_callback, abort=abort, errors=errors))
    for pump in pumps:
        pump.start()
    return pumps


def _start_stdin(proc: subprocess.Popen[bytes], config: RunnerConfig) -> threading.Thread | None:
    if proc.stdin is None or config.stdin_data is None:
        return None
    payload = _stdin_bytes(config)
    thread = threading.Thread(target=_write_stdin, args=(proc.stdin, payload), name="command-runner-stdin")
    thread.start()
    return thread


def _stdin_bytes(config: RunnerConfig) -> bytes:
    data = config.stdin_data
    if isinstance(data, str):
        return data.encode(config.encoding, config.errors)
    if isinstance(data, bytes):
        return data
    if data is None:
        return b""
    raw = data.read()
    if isinstance(raw, str):
        return raw.encode(config.encoding, config.errors)
    return bytes(raw)


def _write_stdin(stream: IO[bytes], payload: bytes) -> None:
    try:
        with contextlib.suppress(Exception):
            stream.write(payload)
    finally:
        _close_quietly(stream)


def _close_quietly(stream: IO[bytes]) -> None:
    """Close a pipe. A failure here must not hide the exception already in flight."""
    try:
        stream.close()
    except Exception:
        return


class _Pump:
    """Drain one pipe so it cannot fill up and stall the child."""

    def __init__(self, stream: IO[bytes], config: RunnerConfig, *, sys_stream: str, callback: object, abort: threading.Event, errors: list[BaseException]) -> None:
        self._stream = stream
        self._config = config
        self._sys_stream = sys_stream
        self._callback = callback
        self._abort = abort
        self._errors = errors
        self.buffer = bytearray()
        self.truncated = False
        self._decoder = codecs.getincrementaldecoder(config.encoding)(config.errors) if config.text else None
        self._thread = threading.Thread(target=self._run, name=f"command-runner-{sys_stream}")
        self._display_lock = threading.Lock()

    def start(self) -> None:
        self._thread.start()

    def join(self) -> None:
        self._thread.join()

    def output(self) -> str | bytes | None:
        if self._config.output_mode in (OutputMode.INHERIT, OutputMode.DISCARD):
            return None
        if self._config.text:
            return bytes(self.buffer).decode(self._config.encoding, self._config.errors)
        return bytes(self.buffer)

    def _run(self) -> None:
        try:
            while True:
                chunk = self._stream.read(65536)
                if not chunk:
                    break
                self._take(chunk)
            if self._decoder is not None:
                tail = self._decoder.decode(b"", final=True)
                if tail:
                    self._emit(tail)
        finally:
            _close_quietly(self._stream)

    def _take(self, chunk: bytes) -> None:
        if store_limited(self.buffer, chunk, self._config.max_output_bytes):
            self.truncated = True
        payload = self._decoder.decode(chunk) if self._decoder is not None else chunk
        self._emit(payload)

    def _emit(self, payload: str | bytes) -> None:
        if payload == "" or payload == b"":
            return
        if self._config.output_mode is OutputMode.STREAM:
            self._display(payload)
        if self._callback is not None and not self._abort.is_set():
            try:
                self._callback(payload)  # type: ignore[operator]
            except Exception as exc:
                self._errors.append(exc)
                self._abort.set()

    def _display(self, payload: str | bytes) -> None:
        target = sys.stdout if self._sys_stream == "stdout" else sys.stderr
        with self._display_lock:
            try:
                if isinstance(payload, str):
                    target.write(payload)
                    target.flush()
                else:
                    target.buffer.write(payload)
                    target.buffer.flush()
            except Exception:
                return


def _pump_output(pumps: list[_Pump], name: str, config: RunnerConfig) -> tuple[str | bytes | None, bool]:
    if config.output_mode in (OutputMode.INHERIT, OutputMode.DISCARD):
        return None, False
    for pump in pumps:
        if pump._sys_stream == name:
            return pump.output(), pump.truncated
    empty: str | bytes = "" if config.text else b""
    return empty, False


def _log_finish(logger: logging.Logger, config: RunnerConfig, policy: RedactionPolicy | None, rendered: str, result: CommandResult) -> None:
    log_event(logger, logging.INFO, f"finished command={rendered} status={result.status.name} returncode={result.returncode} duration={result.duration:.3f}")
    if not config.log_output:
        return
    if isinstance(result.stdout, str):
        log_event(logger, logging.DEBUG, "stdout " + redact_text(result.stdout, policy))
    elif isinstance(result.stdout, bytes):
        log_event(logger, logging.DEBUG, "stdout " + redact_bytes(result.stdout, policy).decode(config.encoding, config.errors))
    if isinstance(result.stderr, str):
        log_event(logger, logging.DEBUG, "stderr " + redact_text(result.stderr, policy))
    elif isinstance(result.stderr, bytes):
        log_event(logger, logging.DEBUG, "stderr " + redact_bytes(result.stderr, policy).decode(config.encoding, config.errors))


def _should_retry(result: CommandResult, policy: RetryPolicy | None, attempt: int) -> bool:
    if policy is None or attempt >= policy.attempts:
        return False
    if result.status in (CommandStatus.SUCCESS, CommandStatus.DRY_RUN):
        return False
    if _status_matches_exception(result.status, policy):
        return True
    return result.status is CommandStatus.FAILED and result.returncode is not None and (policy.retry_on_codes is None or result.returncode in policy.retry_on_codes)


def _exception_is_retryable(exc: CommandCallbackError, policy: RetryPolicy | None, attempt: int) -> bool:
    if policy is None or attempt >= policy.attempts:
        return False
    return any(isinstance(exc, exc_type) for exc_type in policy.retry_on_exceptions)


def _status_matches_exception(status: CommandStatus, policy: RetryPolicy) -> bool:
    mapped: dict[CommandStatus, type[CommandRunnerError]] = {
        CommandStatus.FAILED: CommandFailedError,
        CommandStatus.TIMEOUT: CommandTimeoutError,
        CommandStatus.NOT_FOUND: CommandNotFoundError,
        CommandStatus.PERMISSION_DENIED: CommandPermissionError,
        CommandStatus.CANCELLED: CommandCancelledError,
        CommandStatus.ERROR: CommandExecutionError,
    }
    actual = mapped.get(status)
    if actual is None:
        return False
    return any(issubclass(actual, exc_type) for exc_type in policy.retry_on_exceptions)


def _notify_retry(config: RunnerConfig, attempt: int, result: CommandResult) -> None:
    assert config.retry is not None
    rendered = command_for_log(result.command, result.redaction)
    log_event(logger_for(config.logger), logging.WARNING, f"retry attempt={attempt} command={rendered} status={result.status.name}")
    if config.retry.on_retry is None:
        return
    try:
        config.retry.on_retry(attempt, result)
    except Exception as exc:
        raise CommandCallbackError("retry callback failed", result=result) from exc


def _stamp(result: CommandResult, redacted: tuple[str, ...] | str, policy: RedactionPolicy | None, cwd: Path | None) -> CommandResult:
    now = datetime.now(UTC)
    return make_result(
        command=redacted,
        status=result.status,
        redaction=policy,
        pid=result.pid,
        stdout=result.stdout,
        stderr=result.stderr,
        returncode=result.returncode,
        duration=0.0,
        started_at=now,
        finished_at=now,
        cwd=cwd,
    )


def _empty_error(command: Sequence[str] | str, config: RunnerConfig) -> CommandResult:
    now = datetime.now(UTC)
    return make_result(command=str(command), status=CommandStatus.ERROR, redaction=config.redact, started_at=now, finished_at=now, cwd=config.cwd)


def redact_command_value(command: tuple[str, ...] | str, policy: RedactionPolicy | None) -> tuple[str, ...] | str:
    return redact_command(command, policy)
