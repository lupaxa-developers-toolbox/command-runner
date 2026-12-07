"""In-process counters for commands this process has run."""

from __future__ import annotations

import threading
from dataclasses import dataclass

from lupaxa.command_runner.result import CommandResult
from lupaxa.command_runner.status import CommandStatus


@dataclass(frozen=True)
class MetricsSnapshot:
    """A copy of the counters at one moment."""

    started: int
    finished: int
    succeeded: int
    failed: int
    timed_out: int
    cancelled: int
    dry_runs: int
    total_duration: float


class ExecutionMetrics:
    """Thread-safe counters. The caller owns the instance and can share it.

    A timeout is counted in both ``timed_out`` and ``failed``. A dry run is
    not a success and is not a failure.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.started = 0
        self.finished = 0
        self.succeeded = 0
        self.failed = 0
        self.timed_out = 0
        self.cancelled = 0
        self.dry_runs = 0
        self.total_duration = 0.0

    def record_start(self) -> None:
        """Count one public execution, including a run that will retry."""
        with self._lock:
            self.started += 1

    def record(self, result: CommandResult) -> None:
        """Count the final result of one public execution."""
        with self._lock:
            self.finished += 1
            self.total_duration += result.duration
            if result.dry_run:
                self.dry_runs += 1
            elif result.success:
                self.succeeded += 1
            else:
                self.failed += 1
            if result.timed_out:
                self.timed_out += 1
            if result.status is CommandStatus.CANCELLED:
                self.cancelled += 1

    def snapshot(self) -> MetricsSnapshot:
        """Return the current counters."""
        with self._lock:
            return MetricsSnapshot(
                started=self.started,
                finished=self.finished,
                succeeded=self.succeeded,
                failed=self.failed,
                timed_out=self.timed_out,
                cancelled=self.cancelled,
                dry_runs=self.dry_runs,
                total_duration=self.total_duration,
            )
