"""Asynchronous command execution.

The child is still a thread-owned subprocess. Cancelling the awaiting task
terminates that child and then re-raises ``asyncio.CancelledError``.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Sequence

from lupaxa.command_runner.config import RunnerConfig
from lupaxa.command_runner.execute import execute
from lupaxa.command_runner.result import CommandResult
from lupaxa.command_runner.support import CancelGroup


async def execute_async(command: Sequence[str] | str, config: RunnerConfig) -> CommandResult:
    """Run ``command`` without blocking the event loop.

    Cancellation terminates the child process and releases its pipes, then
    preserves normal ``asyncio`` cancellation.
    """
    group = CancelGroup()
    worker = asyncio.create_task(asyncio.to_thread(execute, command, config, group=group))
    try:
        return await worker
    except asyncio.CancelledError:
        group.cancel(config.termination_grace)
        if not worker.done():
            with contextlib.suppress(Exception):
                await asyncio.shield(worker)
        raise
