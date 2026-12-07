"""Synchronous execution behaviour."""

from __future__ import annotations

import json
import logging
import os
import sys
import threading
import time
from pathlib import Path

import pytest

from lupaxa.command_runner import (
    CommandFailedError,
    CommandPermissionError,
    CommandStatus,
    CommandTimeoutError,
    InvalidCommandError,
    InvalidEnvironmentError,
    InvalidWorkingDirectoryError,
    OutputMode,
    run,
)


def _py(script: str, *args: str) -> list[str]:
    return [sys.executable, "-c", script, *args]


def test_captures_stdout_and_stderr() -> None:
    result = run(_py("import sys; print('out'); print('err', file=sys.stderr)"))
    assert result.status is CommandStatus.SUCCESS
    assert result.success is True
    assert result.returncode == 0
    assert result.stdout is not None and result.stdout.strip() == "out"
    assert result.stderr is not None and result.stderr.strip() == "err"
    assert result.pid is not None
    assert result.duration >= 0
    assert result.started_at is not None and result.finished_at is not None


def test_empty_capture_is_empty_string() -> None:
    result = run(_py("import sys; sys.exit(0)"))
    assert result.stdout == ""
    assert result.stderr == ""


def test_nonzero_exit_returns_result_without_check() -> None:
    result = run(_py("import sys; sys.exit(3)"))
    assert result.status is CommandStatus.FAILED
    assert result.success is False
    assert result.returncode == 3


def test_check_raises_failed_error_with_result() -> None:
    with pytest.raises(CommandFailedError) as caught:
        run(_py("import sys; sys.exit(4)"), check=True)
    assert caught.value.result is not None
    assert caught.value.result.returncode == 4


def test_success_codes_accept_nonzero() -> None:
    result = run(_py("import sys; sys.exit(1)"), success_codes=(0, 1))
    assert result.success is True
    assert result.status is CommandStatus.SUCCESS


def test_missing_executable() -> None:
    result = run(["command-runner-missing-binary-zz"])
    assert result.status is CommandStatus.NOT_FOUND
    assert result.returncode is None
    assert result.success is False


def test_missing_executable_check_raises() -> None:
    from lupaxa.command_runner import CommandNotFoundError

    with pytest.raises(CommandNotFoundError) as caught:
        run(["command-runner-missing-binary-zz"], check=True)
    assert caught.value.result is not None
    assert caught.value.result.status is CommandStatus.NOT_FOUND


def test_directory_is_not_executable(tmp_path: Path) -> None:
    with pytest.raises(CommandPermissionError):
        run([str(tmp_path)], check=True)
    result = run([str(tmp_path)])
    assert result.status is CommandStatus.PERMISSION_DENIED


def test_preserves_argument_boundaries() -> None:
    script = "import json, sys; print(json.dumps(sys.argv[1:]))"
    result = run(_py(script, "a b", "c"))
    assert isinstance(result.stdout, str)
    assert json.loads(result.stdout) == ["a b", "c"]


def test_string_command_requires_shell() -> None:
    with pytest.raises(InvalidCommandError):
        run("echo hello")


def test_shell_rejects_argument_sequence() -> None:
    with pytest.raises(InvalidCommandError):
        run(_py("print('nope')"), shell=True)


def test_shell_string_runs() -> None:
    import shlex

    command = shlex.join([sys.executable, "-c", "print('shell-ok')"])
    result = run(command, shell=True)
    assert result.success is True
    assert isinstance(result.stdout, str)
    assert "shell-ok" in result.stdout


def test_empty_command_is_rejected() -> None:
    with pytest.raises(InvalidCommandError):
        run([])
    with pytest.raises(InvalidCommandError):
        run([""])
    with pytest.raises(InvalidCommandError):
        run("   ", shell=True)


def test_relative_and_absolute_executable() -> None:
    absolute = run([sys.executable, "-c", "print('abs')"])
    assert isinstance(absolute.stdout, str) and "abs" in absolute.stdout
    relative = os.path.relpath(sys.executable)
    result = run([relative, "-c", "print('rel')"], cwd=os.getcwd())
    assert isinstance(result.stdout, str) and "rel" in result.stdout


def test_working_directory_does_not_change_parent(tmp_path: Path) -> None:
    before = os.getcwd()
    script = "import os; print(os.getcwd())"
    result = run(_py(script), cwd=tmp_path)
    assert os.getcwd() == before
    assert result.cwd == tmp_path
    assert isinstance(result.stdout, str)
    assert Path(result.stdout.strip()) == tmp_path


def test_invalid_working_directory_always_raises(tmp_path: Path) -> None:
    with pytest.raises(InvalidWorkingDirectoryError):
        run(_py("print('no')"), cwd=tmp_path / "missing", check=False)


def test_environment_is_isolated(tmp_path: Path) -> None:
    os.environ["CR_PARENT_MARKER"] = "parent"
    script = "import os; print(os.environ.get('CR_PARENT_MARKER', '')); print(os.environ.get('CR_CHILD', '')); print('GONE' if 'CR_REMOVED' not in os.environ else 'KEPT')"
    os.environ["CR_REMOVED"] = "secret"
    try:
        result = run(_py(script), env={"CR_CHILD": "child", "CR_REMOVED": None})
    finally:
        os.environ.pop("CR_REMOVED", None)
        os.environ.pop("CR_PARENT_MARKER", None)
    assert "CR_CHILD" not in os.environ
    assert isinstance(result.stdout, str)
    assert "parent" in result.stdout
    assert "child" in result.stdout
    assert "GONE" in result.stdout


def test_replaced_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CR_SHOULD_NOT_LEAK", "nope")
    script = "import os, sys; print('LEAK' if 'CR_SHOULD_NOT_LEAK' in os.environ else 'CLEAN'); print(os.environ.get('CR_ONLY', ''))"
    env = {"CR_ONLY": "yes"}
    if sys.platform == "win32" and os.environ.get("SYSTEMROOT"):
        env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
    result = run(_py(script), env=env, inherit_env=False)
    assert isinstance(result.stdout, str)
    assert "CLEAN" in result.stdout
    assert "yes" in result.stdout
    assert os.environ["CR_SHOULD_NOT_LEAK"] == "nope"


def test_invalid_environment_value() -> None:
    with pytest.raises(InvalidEnvironmentError):
        run(_py("print('no')"), env={"A": 1})  # type: ignore[dict-item]


def test_stdin_text_and_bytes_and_file() -> None:
    script = "import sys; print(' '.join(sorted(sys.stdin.read().split())))"
    text = run(_py(script), input="banana\napple\norange\n")
    assert isinstance(text.stdout, str)
    assert text.stdout.strip() == "apple banana orange"
    binary = run([sys.executable, "-c", "import sys; sys.stdout.buffer.write(sys.stdin.buffer.read())"], input=b"xyz", text=False)
    assert binary.stdout == b"xyz"
    import io

    streamed = run(_py("import sys; print(sys.stdin.read())"), input=io.StringIO("zzz"))
    assert isinstance(streamed.stdout, str)
    assert "zzz" in streamed.stdout


def test_unicode_and_binary_and_replacement() -> None:
    text = run(_py("print('héllo 你好')"))
    assert isinstance(text.stdout, str)
    assert "héllo 你好" in text.stdout
    binary = run([sys.executable, "-c", "import sys; sys.stdout.buffer.write('héllo'.encode())"], text=False)
    assert binary.stdout == "héllo".encode()
    replaced = run([sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'a\\xffb')"])
    assert isinstance(replaced.stdout, str)
    assert "\ufffd" in replaced.stdout


def test_output_modes_and_callbacks() -> None:
    import io
    from contextlib import redirect_stderr, redirect_stdout

    captured = io.StringIO()
    with redirect_stdout(captured):
        streamed = run(_py("print('live')"), output_mode="stream")
    assert "live" in captured.getvalue()
    assert isinstance(streamed.stdout, str) and "live" in streamed.stdout
    chunks: list[str] = []
    called = run(_py("print('back')"), output_mode=OutputMode.CALLBACK, stdout_callback=chunks.append)
    assert any("back" in chunk for chunk in chunks)
    assert isinstance(called.stdout, str) and "back" in called.stdout
    discarded = run(_py("print('gone')"), output_mode="discard")
    assert discarded.stdout is None
    assert discarded.success is True
    inherited = run(_py("print('pass')"), output_mode="inherit")
    assert inherited.stdout is None
    with redirect_stderr(io.StringIO()):
        run(_py("import sys; print('e', file=sys.stderr)"), output_mode=OutputMode.STREAM)


def test_callback_failure_raises() -> None:
    from lupaxa.command_runner import CommandCallbackError

    def boom(_chunk: str) -> None:
        raise RuntimeError("nope")

    with pytest.raises(CommandCallbackError) as caught:
        run(_py("print('abc')"), output_mode="callback", stdout_callback=boom)
    assert caught.value.result is not None


def test_output_limit_keeps_process_alive() -> None:
    script = "import sys; sys.stdout.buffer.write(b'x' * 50000)"
    result = run([sys.executable, "-c", script], text=False, max_output_bytes=1000)
    assert result.success is True
    assert result.stdout_truncated is True
    assert isinstance(result.stdout, bytes)
    assert len(result.stdout) == 1000


def test_simultaneous_streams_do_not_deadlock() -> None:
    script = "\n".join(
        [
            "import sys",
            "chunk = b'x' * 100000",
            "for _ in range(10):",
            "    sys.stdout.buffer.write(chunk)",
            "    sys.stderr.buffer.write(chunk)",
            "    sys.stdout.buffer.flush()",
            "    sys.stderr.buffer.flush()",
        ]
    )
    started = time.monotonic()
    result = run([sys.executable, "-c", script], text=False, timeout=15)
    assert time.monotonic() - started < 15
    assert result.success is True
    assert isinstance(result.stdout, bytes) and len(result.stdout) == 1_000_000
    assert isinstance(result.stderr, bytes) and len(result.stderr) == 1_000_000


def test_timeout_terminates_process() -> None:
    started = time.monotonic()
    result = run(_py("import time; time.sleep(30)"), timeout=0.3, termination_grace=0.2)
    elapsed = time.monotonic() - started
    assert elapsed < 5
    assert result.timed_out is True
    assert result.status is CommandStatus.TIMEOUT
    assert result.success is False
    with pytest.raises(CommandTimeoutError):
        run(_py("import time; time.sleep(30)"), timeout=0.2, termination_grace=0.1, check=True)


def test_timeout_kills_process_group(tmp_path: Path) -> None:
    marker = tmp_path / "grandchild"
    child = "import pathlib, sys, time; time.sleep(1.2); pathlib.Path(sys.argv[1]).write_text('x')"
    script = "import subprocess, sys, time\nchild, marker = sys.argv[1], sys.argv[2]\nsubprocess.Popen([sys.executable, '-c', child, marker])\ntime.sleep(30)"
    run([sys.executable, "-c", script, child, str(marker)], timeout=0.3, termination_grace=0.2)
    time.sleep(1.5)
    assert not marker.exists()


def test_dry_run_does_not_start_a_process(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    marker = tmp_path / "ran"
    script = "import pathlib, sys; pathlib.Path(sys.argv[1]).write_text('x')"
    with caplog.at_level(logging.INFO, logger="lupaxa.command_runner"):
        result = run(_py(script, str(marker)), dry_run=True, check=True)
    assert not marker.exists()
    assert result.dry_run is True
    assert result.status is CommandStatus.DRY_RUN
    assert result.returncode is None
    assert result.success is False
    assert result.attempts == 0
    assert "dry-run" in caplog.text
    with pytest.raises(Exception, match="dry run"):
        result.raise_for_status()


def test_library_does_not_configure_root_logger(caplog: pytest.LogCaptureFixture) -> None:
    root = logging.getLogger()
    level = root.level
    handlers = list(root.handlers)
    with caplog.at_level(logging.DEBUG, logger="lupaxa.command_runner"):
        result = run(_py("print('logged' + '-output')"))
    assert root.level == level
    assert root.handlers == handlers
    assert isinstance(result.stdout, str)
    assert "logged-output" not in caplog.text
    with caplog.at_level(logging.DEBUG, logger="lupaxa.command_runner"):
        run(_py("print('visible' + '-log')"), log_output=True)
    assert "visible-log" in caplog.text


def test_reader_threads_are_joined() -> None:
    before = threading.active_count()
    run(_py("print('joined')"))
    assert threading.active_count() == before


def test_configuration_errors() -> None:
    from lupaxa.command_runner import CommandConfigurationError

    with pytest.raises(CommandConfigurationError):
        run(_py("print('x')"), timeout=-1)
    with pytest.raises(CommandConfigurationError):
        run(_py("print('x')"), output_mode="sideways")
    with pytest.raises(CommandConfigurationError):
        run(_py("print('x')"), output_mode="discard", stdout_callback=lambda _chunk: None)
    with pytest.raises(CommandConfigurationError):
        run(_py("print('x')"), encoding="not-a-real-encoding")
