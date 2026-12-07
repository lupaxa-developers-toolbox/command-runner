"""A handle for a command that runs on a background thread.

The handle can be waited on or terminated. It is not a detached daemon,
a scheduled job, or a process that outlives this interpreter on purpose.
``wait`` raises ``TimeoutError`` when the caller stops waiting. That does
not stop the child. Call ``terminate`` to stop it.
"""

from __future__ import annotations

import threading
from collections.abc import Sequence

from lupaxa.command_runner.config import RunnerConfig
from lupaxa.command_runner.execute import execute
from lupaxa.command_runner.result import CommandResult
from lupaxa.command_runner.support import CancelGroup


class CommandHandle:
    """One command started in the background."""

    def __init__(self, command: Sequence[str] | str, config: RunnerConfig) -> None:
        self.command = command
        self._config = config
        self._group = CancelGroup()
        self._done = threading.Event()
        self._result: CommandResult | None = None
        self._error: BaseException | None = None
        self._thread = threading.Thread(target=self._run, name="command-runner-handle")
        self._thread.start()

    def _run(self) -> None:
        try:
            self._result = execute(self.command, self._config, group=self._group)
        except BaseException as exc:
            self._error = exc
        finally:
            self._done.set()

    def poll(self) -> CommandResult | None:
        """Return the result when the command has finished, otherwise ``None``."""
        if not self._done.is_set():
            return None
        return self._outcome()

    def wait(self, timeout: float | None = None) -> CommandResult:
        """Block until the command finishes.

        ``timeout`` limits this wait only. It does not change the command's
        own timeout and it does not terminate the child.
        """
        if not self._done.wait(timeout):
            raise TimeoutError("timed out waiting for the background command")
        return self._outcome()

    def terminate(self) -> None:
        """Stop the child if it is still running."""
        self._group.cancel(self._config.termination_grace)

    def _outcome(self) -> CommandResult:
        if self._error is not None:
            raise self._error
        if self._result is None:
            raise RuntimeError("background command finished without a result")
        return self._result
