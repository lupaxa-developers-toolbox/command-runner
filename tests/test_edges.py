"""Edge paths for configuration, retries, batches, and process shutdown."""

from __future__ import annotations

import asyncio
import subprocess
import sys
import time
from pathlib import Path

import pytest

from lupaxa.command_runner import (
    CommandCallbackError,
    CommandConfigurationError,
    CommandFailedError,
    CommandResult,
    CommandRunner,
    CommandStatus,
    InvalidCommandError,
    InvalidEnvironmentError,
    RedactionPolicy,
    RetryPolicy,
    run,
    run_async,
    run_many,
    run_parallel,
)
from lupaxa.command_runner.config import build_config
from lupaxa.command_runner.execute import execute
from lupaxa.command_runner.support import CancelGroup


def _py(script: str) -> list[str]:
    return [sys.executable, "-c", script]


def test_configuration_rejects_bad_values() -> None:
    with pytest.raises(CommandConfigurationError):
        run(_py("print('x')"), env="no")  # type: ignore[arg-type]
    with pytest.raises(InvalidEnvironmentError):
        run(_py("print('x')"), env={"": "x"})
    with pytest.raises(CommandConfigurationError):
        run(_py("print('x')"), success_codes=())
    with pytest.raises(CommandConfigurationError):
        run(_py("print('x')"), success_codes=(True,))  # type: ignore[arg-type]
    with pytest.raises(CommandConfigurationError):
        run(_py("print('x')"), max_output_bytes=-1)
    with pytest.raises(CommandConfigurationError):
        run(_py("print('x')"), errors="not-a-handler")
    with pytest.raises(CommandConfigurationError):
        run(_py("print('x')"), retry=object())  # type: ignore[arg-type]
    with pytest.raises(CommandConfigurationError):
        run(_py("print('x')"), redact=object())  # type: ignore[arg-type]
    with pytest.raises(CommandConfigurationError):
        run(_py("print('x')"), logger=object())  # type: ignore[arg-type]
    with pytest.raises(InvalidCommandError):
        run(b"echo")  # type: ignore[arg-type]


def test_retry_and_redaction_validation() -> None:
    with pytest.raises(CommandConfigurationError):
        RetryPolicy(attempts=0)
    with pytest.raises(CommandConfigurationError):
        RetryPolicy(delay=-1)
    with pytest.raises(CommandConfigurationError):
        RetryPolicy(retry_on_codes=(True,))  # type: ignore[arg-type]
    with pytest.raises(CommandConfigurationError):
        RetryPolicy(retry_on_exceptions=(object,))  # type: ignore[arg-type]
    with pytest.raises(CommandConfigurationError):
        RedactionPolicy(positions=(-1,))
    with pytest.raises(CommandConfigurationError):
        RedactionPolicy(values=(1,))  # type: ignore[arg-type]
    policy = RedactionPolicy(values=("secret", ""), env_names=("MISSING",))
    assert "secret" not in repr(policy)
    assert policy.with_env(None) is policy
    assert policy.with_env({"OTHER": "x"}) is policy
    assert format_without_policy() == "tool arg"


def format_without_policy() -> str:
    from lupaxa.command_runner import format_command

    return format_command(["tool", "arg"])


def test_merged_config_and_small_capture() -> None:
    config = build_config(timeout=1)
    assert config.merged({}).timeout == 1
    assert config.merged({"timeout": 3}).timeout == 3
    exact = run(_py("import sys; sys.stdout.buffer.write(b'abcd')"), text=False, max_output_bytes=100)
    assert exact.stdout == b"abcd"
    assert exact.stdout_truncated is False


def test_second_chunk_after_the_limit_is_truncated() -> None:
    script = "import sys, time\nsys.stdout.buffer.write(b'x' * 50)\nsys.stdout.buffer.flush()\ntime.sleep(0.15)\nsys.stdout.buffer.write(b'y' * 50)"
    result = run(_py(script), text=False, max_output_bytes=50)
    assert result.success is True
    assert result.stdout_truncated is True
    assert isinstance(result.stdout, bytes)
    assert len(result.stdout) == 50


def test_ignored_sigterm_is_killed(tmp_path: Path) -> None:
    script = "import signal, time\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\ntime.sleep(30)"
    started = time.monotonic()
    result = run(_py(script), timeout=0.2, termination_grace=0.15, cwd=tmp_path)
    assert time.monotonic() - started < 5
    assert result.status is CommandStatus.TIMEOUT


def test_callback_failure_can_be_retried() -> None:
    seen = {"count": 0}

    def callback(_chunk: str) -> None:
        seen["count"] += 1
        if seen["count"] == 1:
            raise RuntimeError("once")

    result = run(
        _py("print('again')"),
        output_mode="callback",
        stdout_callback=callback,
        retry=RetryPolicy(attempts=2, delay=0.05, jitter=0.01, retry_on_exceptions=(CommandCallbackError,)),
    )
    assert result.success is True
    assert result.attempts == 2


def test_parallel_edges() -> None:
    assert run_parallel([]) == ()
    ordered = run_parallel([_py("print('a')"), _py("print('b')")])
    assert [item.stdout.strip() if isinstance(item.stdout, str) else "" for item in ordered] == ["a", "b"]
    with pytest.raises(CommandConfigurationError):
        run_parallel([_py("print('a')")], max_workers=0)
    with pytest.raises(CommandFailedError):
        run_parallel([_py("import sys; sys.exit(4)")], check=True)


def test_fail_fast_skips_commands_that_have_not_started(tmp_path: Path) -> None:
    marker = tmp_path / "second"
    first = "import sys; raise SystemExit(1)"
    second = "import pathlib, sys, time; time.sleep(2); pathlib.Path(sys.argv[1]).write_text('x')"
    results = run_parallel([[sys.executable, "-c", first], [sys.executable, "-c", second, str(marker)]], max_workers=1, fail_fast=True)
    time.sleep(0.3)
    assert results[0].status is CommandStatus.FAILED
    assert results[1].status is CommandStatus.CANCELLED
    assert results[1].attempts == 0
    assert not marker.exists()


def test_parallel_callback_error_cancels_the_batch() -> None:
    def boom(_chunk: str) -> None:
        raise RuntimeError("stop")

    with pytest.raises(CommandCallbackError):
        run_parallel([_py("print('x')")], output_mode="callback", stdout_callback=boom)


def test_runner_batch_methods_and_stdin_mapping() -> None:
    runner = CommandRunner(check=False)

    async def exercise() -> None:
        result = await runner.run_async(_py("print('runner')"))
        assert isinstance(result.stdout, str)
        assert "runner" in result.stdout
        mapped = await run_async(_py("import sys; print(sys.stdin.read())"), input="piped")
        assert isinstance(mapped.stdout, str)
        assert "piped" in mapped.stdout

    asyncio.run(exercise())
    many = runner.run_many([_py("print('m')")])
    assert isinstance(many[0].stdout, str)
    assert "m" in many[0].stdout
    parallel = runner.run_parallel([_py("print('p')")])
    assert isinstance(parallel[0].stdout, str)
    assert "p" in parallel[0].stdout
    echoed = run_many([_py("import sys; print(sys.stdin.read())")], input="batch")
    assert isinstance(echoed[0].stdout, str)
    assert "batch" in echoed[0].stdout


def test_cancelled_group_does_not_spawn() -> None:
    group = CancelGroup()
    group.cancel(0.1)
    result = execute([sys.executable, "-c", "print('no')"], build_config(), group=group)
    assert result.status is CommandStatus.CANCELLED
    assert result.attempts == 1


def test_register_terminates_a_process_started_after_cancel() -> None:
    group = CancelGroup()
    group.cancel(0.1)
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], start_new_session=True)
    group.register(proc, 0.1)
    proc.wait(timeout=2)
    assert proc.returncode is not None


def test_binary_stream_and_log_output(caplog: pytest.LogCaptureFixture) -> None:
    import logging

    with caplog.at_level(logging.DEBUG, logger="lupaxa.command_runner"):
        result = run(_py("import sys; sys.stdout.buffer.write(b'xy'); sys.stderr.buffer.write(b'zw')"), text=False, output_mode="stream", log_output=True)
    assert result.stdout == b"xy"
    assert result.stderr == b"zw"
    assert "xy" in caplog.text
    assert "zw" in caplog.text


def test_incomplete_utf8_is_replaced() -> None:
    result = run(_py("import sys; sys.stdout.buffer.write(b'\\xc3')"), errors="replace")
    assert result.success is True
    assert isinstance(result.stdout, str)
    assert result.stdout != ""


def test_result_without_timestamps_serialises_nulls() -> None:
    result = CommandResult(command=("tool",), status=CommandStatus.SUCCESS, success=True)
    payload = result.to_dict()
    assert payload["stdout"] is None
    assert payload["started_at"] is None
    result.raise_for_status()


def test_stderr_text_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    import logging

    with caplog.at_level(logging.DEBUG, logger="lupaxa.command_runner"):
        run(_py("import sys; sys.stderr.write('err-text')"), log_output=True)
    assert "err-text" in caplog.text
