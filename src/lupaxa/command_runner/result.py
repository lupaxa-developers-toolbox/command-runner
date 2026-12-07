"""Structured result of one command attempt."""

from __future__ import annotations

import base64
import json
import shlex
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from lupaxa.command_runner.exceptions import CommandCancelledError, CommandExecutionError, CommandFailedError, CommandNotFoundError, CommandPermissionError, CommandTimeoutError
from lupaxa.command_runner.redaction import RedactionPolicy, redact_bytes, redact_text
from lupaxa.command_runner.resources import ResourceUsage
from lupaxa.command_runner.status import CommandStatus

_STATUS_ERRORS: dict[CommandStatus, type[CommandExecutionError]] = {
    CommandStatus.FAILED: CommandFailedError,
    CommandStatus.TIMEOUT: CommandTimeoutError,
    CommandStatus.NOT_FOUND: CommandNotFoundError,
    CommandStatus.PERMISSION_DENIED: CommandPermissionError,
    CommandStatus.CANCELLED: CommandCancelledError,
    CommandStatus.ERROR: CommandExecutionError,
    CommandStatus.DRY_RUN: CommandExecutionError,
}


@dataclass(frozen=True)
class CommandResult:
    """Outcome of an attempted command.

    ``command`` is already redacted. ``stdout`` and ``stderr`` keep the captured
    bytes or text so the caller can use them. ``to_dict`` and ``to_json`` redact
    those streams. ``repr`` omits them.
    """

    command: tuple[str, ...] | str
    status: CommandStatus
    success: bool
    duration: float = 0.0
    pid: int | None = None
    stdout: str | bytes | None = field(default=None, repr=False)
    stderr: str | bytes | None = field(default=None, repr=False)
    returncode: int | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    cwd: Path | None = None
    timed_out: bool = False
    dry_run: bool = False
    attempts: int = 1
    history: tuple[CommandResult, ...] = ()
    stdout_truncated: bool = False
    stderr_truncated: bool = False
    resources: ResourceUsage | None = None
    redaction: RedactionPolicy | None = field(default=None, repr=False, compare=False)

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-compatible dictionary with secrets redacted."""
        return {
            "command": list(self.command) if isinstance(self.command, tuple) else self.command,
            "status": self.status.name,
            "pid": self.pid,
            "stdout": _encoded_output(self.stdout, self.redaction),
            "stderr": _encoded_output(self.stderr, self.redaction),
            "returncode": self.returncode,
            "success": self.success,
            "duration": self.duration,
            "started_at": _timestamp(self.started_at),
            "finished_at": _timestamp(self.finished_at),
            "cwd": None if self.cwd is None else str(self.cwd),
            "timed_out": self.timed_out,
            "dry_run": self.dry_run,
            "attempts": self.attempts,
            "history": [item.to_dict() for item in self.history],
            "stdout_truncated": self.stdout_truncated,
            "stderr_truncated": self.stderr_truncated,
            "resources": None if self.resources is None else self.resources.to_dict(),
        }

    def to_json(self) -> str:
        """Return ``to_dict()`` encoded as JSON."""
        return json.dumps(self.to_dict(), ensure_ascii=False)

    def raise_for_status(self) -> None:
        """Raise when this attempt did not succeed.

        A dry run raises ``CommandExecutionError`` because the command was not
        executed. ``run(..., check=True)`` does not raise for a dry run; this
        method does, because the status is not success.
        """
        if self.status is CommandStatus.SUCCESS:
            return
        message = _failure_message(self)
        exc_type = _STATUS_ERRORS.get(self.status, CommandExecutionError)
        raise exc_type(message, result=self)


def make_result(
    *,
    command: tuple[str, ...] | str,
    status: CommandStatus,
    redaction: RedactionPolicy | None,
    pid: int | None = None,
    stdout: str | bytes | None = None,
    stderr: str | bytes | None = None,
    returncode: int | None = None,
    duration: float = 0.0,
    started_at: datetime | None = None,
    finished_at: datetime | None = None,
    cwd: Path | None = None,
    timed_out: bool = False,
    dry_run: bool = False,
    attempts: int = 1,
    history: tuple[CommandResult, ...] = (),
    stdout_truncated: bool = False,
    stderr_truncated: bool = False,
    resources: ResourceUsage | None = None,
) -> CommandResult:
    """Build a result whose ``success`` flag follows ``status``."""
    return CommandResult(
        command=command,
        status=status,
        success=status is CommandStatus.SUCCESS,
        duration=duration,
        pid=pid,
        stdout=stdout,
        stderr=stderr,
        returncode=returncode,
        started_at=started_at,
        finished_at=finished_at,
        cwd=cwd,
        timed_out=timed_out,
        dry_run=dry_run,
        attempts=attempts,
        history=history,
        stdout_truncated=stdout_truncated,
        stderr_truncated=stderr_truncated,
        resources=resources,
        redaction=redaction,
    )


def maybe_raise(result: CommandResult, check: bool) -> CommandResult:
    """Raise for an operational failure when ``check`` is set.

    Dry runs stay as results. The command was skipped on purpose, including
    when exception checking is enabled.
    """
    if check and result.status not in (CommandStatus.SUCCESS, CommandStatus.DRY_RUN):
        result.raise_for_status()
    return result


def _encoded_output(value: str | bytes | None, policy: RedactionPolicy | None) -> object:
    if value is None:
        return None
    if isinstance(value, bytes):
        hidden = redact_bytes(value, policy)
        return {"base64": base64.b64encode(hidden).decode("ascii")}
    return redact_text(value, policy)


def _timestamp(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.isoformat()


def _failure_message(result: CommandResult) -> str:
    if result.status is CommandStatus.DRY_RUN:
        return "command was not executed (dry run)"
    rendered = result.command if isinstance(result.command, str) else shlex.join(result.command)
    detail = f"exit {result.returncode}" if result.returncode is not None else result.status.value
    return f"command {detail}: {rendered}"
