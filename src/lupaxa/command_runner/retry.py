"""Retry policy for commands that are safe to repeat."""

from __future__ import annotations

import random
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from lupaxa.command_runner.exceptions import CommandConfigurationError

if TYPE_CHECKING:
    from lupaxa.command_runner.result import CommandResult


@dataclass(frozen=True)
class RetryPolicy:
    """How many times a matching failure may be executed, and how long to wait.

    ``attempts`` is the maximum number of executions, including the first.
    ``retry_on_codes`` selects unacceptable exit codes. ``None`` selects every
    unacceptable exit code. An empty tuple selects none. Timeouts, missing
    executables, and other operational failures are retried only when their
    exception type is listed in ``retry_on_exceptions``.

    The caller has to know the command is safe to run more than once.
    """

    attempts: int = 1
    delay: float = 0.0
    backoff: float = 1.0
    max_delay: float | None = None
    jitter: float = 0.0
    retry_on_codes: tuple[int, ...] | None = None
    retry_on_exceptions: tuple[type[BaseException], ...] = ()
    on_retry: Callable[[int, CommandResult], None] | None = None

    def __post_init__(self) -> None:
        if isinstance(self.attempts, bool) or not isinstance(self.attempts, int) or self.attempts < 1:
            raise CommandConfigurationError("retry attempts must be an integer >= 1")
        object.__setattr__(self, "delay", _non_negative("retry delay", self.delay))
        object.__setattr__(self, "backoff", _non_negative("retry backoff", self.backoff))
        object.__setattr__(self, "jitter", _non_negative("retry jitter", self.jitter))
        if self.max_delay is not None:
            object.__setattr__(self, "max_delay", _non_negative("retry max_delay", self.max_delay))
        if self.retry_on_codes is not None:
            codes: list[int] = []
            for code in self.retry_on_codes:
                if isinstance(code, bool) or not isinstance(code, int):
                    raise CommandConfigurationError("retry_on_codes must be integers")
                codes.append(code)
            object.__setattr__(self, "retry_on_codes", tuple(codes))
        for exc_type in self.retry_on_exceptions:
            if not isinstance(exc_type, type) or not issubclass(exc_type, BaseException):
                raise CommandConfigurationError("retry_on_exceptions must be exception types")
        object.__setattr__(self, "retry_on_exceptions", tuple(self.retry_on_exceptions))


def retry_delay(policy: RetryPolicy, failed_attempts: int) -> float:
    """Return the delay before the next attempt. ``failed_attempts`` starts at 1."""
    power = failed_attempts - 1
    delay = policy.delay * (policy.backoff**power)
    if policy.max_delay is not None:
        delay = min(delay, policy.max_delay)
    if policy.jitter:
        delay += random.uniform(0, policy.jitter)
    return max(0.0, delay)


def sleep_retry(policy: RetryPolicy, failed_attempts: int, stop: threading.Event | None = None) -> None:
    """Wait for the configured retry delay. ``stop`` interrupts the wait."""
    delay = retry_delay(policy, failed_attempts)
    if delay <= 0:
        return
    deadline = time.monotonic() + delay
    while True:
        if stop is not None and stop.is_set():
            return
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        time.sleep(min(0.05, remaining))


def _non_negative(label: str, value: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        raise CommandConfigurationError(f"{label} must be a number >= 0")
    return float(value)
