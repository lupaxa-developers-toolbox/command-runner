"""Command validation, child environment, and process-tree termination."""

from __future__ import annotations

import logging
import os
import shlex
import signal
import subprocess
import threading
import time
from collections.abc import Mapping, Sequence
from pathlib import Path

from lupaxa.command_runner.exceptions import InvalidCommandError, InvalidEnvironmentError, InvalidWorkingDirectoryError
from lupaxa.command_runner.redaction import RedactionPolicy, redact_command, redact_text
from lupaxa.command_runner.resources import ResourceUsage, poll_process
from lupaxa.command_runner.status import OutputMode


class CancelGroup:
    """Shared cancel flag for parallel commands.

    When fail-fast is enabled, commands that have not started are skipped and
    commands that are already running are terminated.
    """

    def __init__(self) -> None:
        self.cancelled = threading.Event()
        self._procs: list[subprocess.Popen[bytes]] = []
        self._lock = threading.Lock()

    def register(self, proc: subprocess.Popen[bytes], grace: float) -> None:
        """Track a live process. Terminate it immediately when already cancelled."""
        with self._lock:
            self._procs.append(proc)
            cancel_now = self.cancelled.is_set()
        if cancel_now:
            terminate_tree(proc, grace, session=os.name != "nt", logger=None)

    def cancel(self, grace: float) -> None:
        """Stop every tracked process and reject processes that start later."""
        self.cancelled.set()
        with self._lock:
            procs = list(self._procs)
        for proc in procs:
            terminate_tree(proc, grace, session=os.name != "nt", logger=None)


def logger_for(logger: logging.Logger | None) -> logging.Logger:
    """Return the caller logger, or the library logger.

    This does not attach handlers and does not change the root logger.
    """
    if logger is not None:
        return logger
    return logging.getLogger("lupaxa.command_runner")


def log_event(logger: logging.Logger, level: int, message: str) -> None:
    """Write one library log line."""
    logger.log(level, message)


def normalize_command(command: Sequence[str] | str, *, shell: bool) -> tuple[str, ...] | str:
    """Return a shell string or an argument vector.

    A string runs only when ``shell`` is true. A sequence is never joined into
    a shell command. ``shell=True`` with a sequence is rejected.
    """
    if isinstance(command, bytes) or not isinstance(command, (str, Sequence)):
        raise InvalidCommandError("command must be a string or a sequence of strings")
    if shell:
        if not isinstance(command, str):
            raise InvalidCommandError("shell=True requires a command string; argument sequences are not concatenated into a shell command")
        if command.strip() == "":
            raise InvalidCommandError("command is empty")
        return command
    if isinstance(command, str):
        raise InvalidCommandError("string commands require shell=True")
    argv = tuple(command)
    if not argv or any(not isinstance(part, str) or part == "" for part in argv):
        raise InvalidCommandError("command must be a non-empty sequence of non-empty strings")
    return argv


def resolve_cwd(cwd: Path | None) -> Path | None:
    """Return the child working directory without changing the parent process."""
    if cwd is None:
        return None
    path = Path(cwd)
    if not path.is_dir():
        raise InvalidWorkingDirectoryError(f"working directory is not a directory: {path}")
    return path


def prepare_env(inherit_env: bool, env: Mapping[str, str | None] | None, policy: RedactionPolicy | None) -> tuple[dict[str, str] | None, RedactionPolicy | None]:
    """Build the child environment and extend redaction with named variable values.

    ``None`` means the child inherits the parent environment unchanged. The
    parent ``os.environ`` mapping is never written.
    """
    if env is not None and not isinstance(env, Mapping):
        raise InvalidEnvironmentError("env must be a mapping")
    if env is None and inherit_env:
        source: Mapping[str, str] | None = os.environ
        child: dict[str, str] | None = None
    else:
        child = dict(os.environ) if inherit_env else {}
        if env is not None:
            for key, value in env.items():
                if not isinstance(key, str) or key == "":
                    raise InvalidEnvironmentError("environment names must be non-empty strings")
                if value is None:
                    child.pop(key, None)
                elif isinstance(value, str):
                    child[key] = value
                else:
                    raise InvalidEnvironmentError(f"environment value for {key} must be a string or None")
        source = child
    if policy is not None:
        policy = policy.with_env(source)
    return child, policy


def stream_destination(mode: OutputMode) -> int | None:
    """Return the subprocess destination for one standard stream."""
    if mode in (OutputMode.CAPTURE, OutputMode.STREAM, OutputMode.CALLBACK):
        return subprocess.PIPE
    if mode is OutputMode.DISCARD:
        return subprocess.DEVNULL
    return None


def store_limited(buffer: bytearray, chunk: bytes, limit: int | None) -> bool:
    """Append ``chunk`` up to ``limit``. Return whether this chunk was truncated."""
    if limit is None:
        buffer.extend(chunk)
        return False
    room = limit - len(buffer)
    if room <= 0:
        return True
    if len(chunk) <= room:
        buffer.extend(chunk)
        return False
    buffer.extend(chunk[:room])
    return True


def process_group_options() -> tuple[bool, int]:
    """Return ``start_new_session`` and the Windows creation flag.

    POSIX children start a new session so a timeout can signal the process
    group. Windows uses ``CREATE_NEW_PROCESS_GROUP`` so ``taskkill /T`` can
    reach the tree. The flag is zero on other platforms.
    """
    if os.name != "nt":
        return True, 0
    return False, int(getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))


def terminate_tree(proc: subprocess.Popen[bytes], grace: float, *, session: bool, logger: logging.Logger | None = None) -> ResourceUsage | None:
    """Ask the process to stop, wait, then force it and its children to stop.

    On POSIX the child is a session leader and the signal goes to the process
    group. On Windows ``taskkill /T`` stops the process tree when it is
    available; otherwise the direct child is killed. The return value is the
    resource sample from the reap, when the platform provides one.
    """
    code, usage = poll_process(proc)
    if code is not None:
        return usage
    log = logger if logger is not None else logging.getLogger("lupaxa.command_runner")
    log.warning("terminating pid=%s", proc.pid)
    if os.name == "nt":
        return _terminate_windows(proc, grace)
    return _terminate_posix(proc, grace, session=session)


def command_for_log(command: tuple[str, ...] | str, policy: RedactionPolicy | None) -> str:
    """Return a redacted single-line command for a log record."""
    redacted = redact_command(command, policy)
    if isinstance(redacted, str):
        return redact_text(redacted, policy)
    return redact_text(subprocess.list2cmdline(redacted) if os.name == "nt" else _join(redacted), policy)


def _join(argv: tuple[str, ...]) -> str:
    return shlex.join(argv)


def _terminate_posix(proc: subprocess.Popen[bytes], grace: float, *, session: bool) -> ResourceUsage | None:
    try:
        if session:
            os.killpg(proc.pid, signal.SIGTERM)
        else:
            proc.terminate()
    except ProcessLookupError:
        _code, usage = poll_process(proc)
        return usage
    except PermissionError:
        proc.terminate()
    usage = _reap(proc, grace)
    if proc.returncode is not None:
        return usage
    try:
        if session:
            os.killpg(proc.pid, signal.SIGKILL)
        else:
            proc.kill()
    except ProcessLookupError:
        _code, extra = poll_process(proc)
        return extra or usage
    extra = _reap(proc, grace)
    return extra or usage


def _terminate_windows(proc: subprocess.Popen[bytes], grace: float) -> ResourceUsage | None:
    try:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], check=False, capture_output=True)
    except OSError:
        proc.kill()
    usage = _reap(proc, grace)
    if proc.returncode is not None:
        return usage
    proc.kill()
    extra = _reap(proc, grace)
    return extra or usage


def _reap(proc: subprocess.Popen[bytes], grace: float) -> ResourceUsage | None:
    deadline = time.monotonic() + max(0.0, grace)
    usage: ResourceUsage | None = None
    while True:
        code, sample = poll_process(proc)
        if sample is not None:
            usage = sample
        if code is not None:
            return usage
        if time.monotonic() >= deadline:
            return usage
        time.sleep(min(0.05, max(0.0, deadline - time.monotonic())))
