"""Callbacks around the start, timeout, and finish of a command."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from lupaxa.command_runner.exceptions import CommandCallbackError

if TYPE_CHECKING:
    from lupaxa.command_runner.result import CommandResult


@dataclass(frozen=True)
class ExecutionHooks:
    """Optional callbacks. A raising callback becomes ``CommandCallbackError``.

    ``on_start`` receives the redacted command. ``on_timeout`` receives the
    attempt that timed out. ``on_finish`` receives the final result, after
    retries. Hooks do not replace retry's own ``on_retry`` callback.
    """

    on_start: Callable[[tuple[str, ...] | str], None] | None = None
    on_timeout: Callable[[CommandResult], None] | None = None
    on_finish: Callable[[CommandResult], None] | None = None


def call_hook(hook: Callable[..., None] | None, *args: object, label: str, result: CommandResult | None) -> None:
    """Call ``hook`` when it is set. User exceptions are wrapped."""
    if hook is None:
        return
    try:
        hook(*args)
    except Exception as exc:
        raise CommandCallbackError(f"{label} hook failed", result=result) from exc
