"""Retries, batches, async cancellation, and runner precedence."""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

import pytest

from lupaxa.command_runner import CommandRunner, CommandStatus, CommandTimeoutError, RetryPolicy, run, run_async, run_many, run_parallel


def _py(script: str, *args: str) -> list[str]:
    return [sys.executable, "-c", script, *args]


def test_retry_until_success(tmp_path: Path) -> None:
    counter = tmp_path / "count"
    script = "import pathlib, sys\npath = pathlib.Path(sys.argv[1])\nn = int(path.read_text()) if path.exists() else 0\nn += 1\npath.write_text(str(n))\nraise SystemExit(0 if n >= 3 else 1)\n"
    seen: list[int] = []

    def on_retry(attempt: int, _result: object) -> None:
        seen.append(attempt)

    result = run(_py(script, str(counter)), retry=RetryPolicy(attempts=5, delay=0, on_retry=on_retry))
    assert result.success is True
    assert result.attempts == 3
    assert len(result.history) == 2
    assert [item.returncode for item in result.history] == [1, 1]
    assert seen == [1, 2]


def test_retry_ignores_unlisted_exit_code(tmp_path: Path) -> None:
    counter = tmp_path / "count"
    script = "import pathlib, sys\npath = pathlib.Path(sys.argv[1])\npath.write_text(str(int(path.read_text()) + 1) if path.exists() else '1')\nraise SystemExit(2)\n"
    result = run(_py(script, str(counter)), retry=RetryPolicy(attempts=4, delay=0, retry_on_codes=(1,)))
    assert result.attempts == 1
    assert result.returncode == 2
    assert counter.read_text() == "1"


def test_retry_timeout_when_requested(tmp_path: Path) -> None:
    marker = tmp_path / "seen"
    script = "import pathlib, sys, time\npath = pathlib.Path(sys.argv[1])\nif path.exists():\n    raise SystemExit(0)\npath.write_text('1')\ntime.sleep(30)\n"
    started = time.monotonic()
    result = run(_py(script, str(marker)), timeout=0.2, termination_grace=0.1, retry=RetryPolicy(attempts=3, delay=0, retry_on_codes=(), retry_on_exceptions=(CommandTimeoutError,)))
    assert time.monotonic() - started < 5
    assert result.success is True
    assert result.attempts == 2
    assert result.history[0].status is CommandStatus.TIMEOUT


def test_max_delay_caps_backoff() -> None:
    started = time.monotonic()
    result = run(_py("import sys; sys.exit(1)"), retry=RetryPolicy(attempts=2, delay=30, backoff=4, max_delay=0))
    assert time.monotonic() - started < 2
    assert result.attempts == 2


def test_retry_callback_failure() -> None:
    from lupaxa.command_runner import CommandCallbackError

    def boom(_attempt: int, _result: object) -> None:
        raise RuntimeError("stop")

    with pytest.raises(CommandCallbackError):
        run(_py("import sys; sys.exit(1)"), retry=RetryPolicy(attempts=3, delay=0, on_retry=boom))


def test_run_many_stops_on_failure(tmp_path: Path) -> None:
    marker = tmp_path / "later"
    write = "import pathlib, sys; pathlib.Path(sys.argv[1]).write_text('x')"
    stopped = run_many([_py("print('a')"), _py("import sys; sys.exit(1)"), _py(write, str(marker))], stop_on_failure=True)
    assert len(stopped) == 2
    assert not marker.exists()
    continued = run_many([_py("print('a')"), _py("import sys; sys.exit(1)"), _py(write, str(marker))], stop_on_failure=False)
    assert len(continued) == 3
    assert marker.exists()
    assert [item.stdout.strip() if isinstance(item.stdout, str) else "" for item in run_many([_py("print('a')"), _py("print('b')")])] == ["a", "b"]


def test_run_parallel_preserves_order_and_output() -> None:
    script = "import sys, time\nn = sys.argv[1]\ntime.sleep(0.05 * (3 - int(n)))\nprint(n * 20)\n"
    results = run_parallel([_py(script, str(index)) for index in range(3)], max_workers=3)
    assert [result.stdout.strip() if isinstance(result.stdout, str) else "" for result in results] == ["0" * 20, "1" * 20, "2" * 20]


def test_run_parallel_fail_fast_terminates_running_commands(tmp_path: Path) -> None:
    failed = tmp_path / "failed"
    slow = tmp_path / "slow"
    fail_script = "import pathlib, sys; pathlib.Path(sys.argv[1]).write_text('f'); raise SystemExit(1)"
    slow_script = "import pathlib, sys, time; time.sleep(2); pathlib.Path(sys.argv[1]).write_text('s')"
    results = run_parallel(
        [_py(fail_script, str(failed)), _py(slow_script, str(slow)), _py(slow_script, str(tmp_path / "other"))],
        max_workers=3,
        fail_fast=True,
    )
    time.sleep(2.4)
    assert results[0].status is CommandStatus.FAILED
    assert failed.exists()
    assert not slow.exists()
    assert len(results) == 3
    assert results[0].command


def test_runner_precedence() -> None:
    runner = CommandRunner(check=True, timeout=0.2, termination_grace=0.1)
    overridden = runner.run(_py("import sys; sys.exit(1)"), check=False)
    assert overridden.status is CommandStatus.FAILED
    allowed = runner.run(_py("import time; time.sleep(0.4); print('later')"), timeout=2)
    assert allowed.success is True
    with pytest.raises(CommandTimeoutError):
        runner.run(_py("import time; time.sleep(5)"))
    with pytest.raises(AttributeError):
        runner.config.timeout = 1  # type: ignore[misc]


def test_async_run_and_cancellation(tmp_path: Path) -> None:
    marker = tmp_path / "async-finished"

    async def exercise() -> None:
        result = await run_async(_py("print('async')"))
        assert isinstance(result.stdout, str)
        assert "async" in result.stdout
        script = "import pathlib, sys, time; time.sleep(1.2); pathlib.Path(sys.argv[1]).write_text('x')"
        task = asyncio.create_task(run_async(_py(script, str(marker))))
        await asyncio.sleep(0.2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    started = time.monotonic()
    asyncio.run(exercise())
    time.sleep(1.6)
    assert time.monotonic() - started < 5
    assert not marker.exists()


def test_module_exports() -> None:
    import lupaxa.command_runner as package

    names = (
        "run",
        "run_async",
        "run_many",
        "run_parallel",
        "exists",
        "which",
        "require",
        "format_command",
        "CommandRunner",
        "CommandResult",
        "RunnerConfig",
        "RetryPolicy",
        "RedactionPolicy",
        "CommandStatus",
        "OutputMode",
    )
    for name in names:
        assert hasattr(package, name)
