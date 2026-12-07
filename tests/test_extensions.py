"""Pipelines, background handles, hooks, backends, metrics, history, config, and the CLI."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from lupaxa.command_runner import (
    CommandConfigurationError,
    CommandHandle,
    CommandRunner,
    CommandStatus,
    ExecutionHooks,
    ExecutionMetrics,
    SubprocessBackend,
    format_rss,
    format_status,
    load_config,
    read_history,
    run,
    run_pipeline,
    start,
)
from lupaxa.command_runner.cli import main


def _py(script: str, *args: str) -> list[str]:
    return [sys.executable, "-c", script, *args]


def test_pipeline_feeds_stdout_into_the_next_command() -> None:
    results = run_pipeline([_py("print('hello')"), _py("import sys; print(sys.stdin.read().strip().upper())")])
    assert len(results) == 2
    assert isinstance(results[1].stdout, str)
    assert results[1].stdout.strip() == "HELLO"


def test_pipeline_stops_on_failure(tmp_path: Path) -> None:
    marker = tmp_path / "later"
    write = "import pathlib, sys; pathlib.Path(sys.argv[1]).write_text('x')"
    results = run_pipeline([_py("import sys; raise SystemExit(1)"), _py(write, str(marker))])
    assert len(results) == 1
    assert results[0].status is CommandStatus.FAILED
    assert not marker.exists()
    with pytest.raises(CommandConfigurationError):
        run_pipeline([_py("print('x')")], shell=True)
    with pytest.raises(CommandConfigurationError):
        run_pipeline([])


def test_background_handle_can_be_terminated() -> None:
    handle = start(_py("import time; time.sleep(30)"), termination_grace=0.1)
    assert isinstance(handle, CommandHandle)
    assert handle.poll() is None
    handle.terminate()
    result = handle.wait(timeout=5)
    assert result.status is CommandStatus.CANCELLED
    waiting = start(_py("import time; time.sleep(30)"), termination_grace=0.1)
    with pytest.raises(TimeoutError):
        waiting.wait(timeout=0.05)
    waiting.terminate()
    waiting.wait(timeout=5)


def test_hooks_see_the_redacted_command_and_the_final_result() -> None:
    seen: list[object] = []
    hooks = ExecutionHooks(
        on_start=lambda command: seen.append(command),
        on_finish=lambda result: seen.append(result.success),
    )
    result = run(_py("print('token-value')"), hooks=hooks, redact_values=["token-value"])
    assert result.success is True
    assert seen[1] is True
    assert "token-value" not in str(seen[0])


def test_custom_backend_launches_the_command() -> None:
    class Spy(SubprocessBackend):
        def __init__(self) -> None:
            self.seen: list[object] = []

        def spawn(self, args: tuple[str, ...] | str, **kwargs: object) -> object:
            self.seen.append(args)
            return super().spawn(args, **kwargs)  # type: ignore[arg-type]

    spy = Spy()
    result = run(_py("print('backend')"), backend=spy)
    assert result.success is True
    assert spy.seen


def test_resource_usage_is_recorded() -> None:
    result = run(_py("print('resources')"))
    assert result.resources is not None
    assert result.resources.user_time is not None
    assert result.resources.max_rss is not None
    assert result.resources.max_rss >= 0
    assert "max_rss" in result.to_json()


def test_metrics_count_success_and_failure() -> None:
    metrics = ExecutionMetrics()
    run(_py("print('ok')"), metrics=metrics)
    run(_py("import sys; raise SystemExit(1)"), metrics=metrics)
    run(_py("print('skip')"), metrics=metrics, dry_run=True)
    snapshot = metrics.snapshot()
    assert snapshot.started == 3
    assert snapshot.finished == 3
    assert snapshot.succeeded == 1
    assert snapshot.failed == 1
    assert snapshot.dry_runs == 1
    runner = CommandRunner()
    runner.run(_py("print('runner')"))
    assert runner.metrics.snapshot().succeeded == 1


def test_history_file_redacts_secrets(tmp_path: Path) -> None:
    path = tmp_path / "history.jsonl"
    run(_py("print('super-secret')"), redact_values=["super-secret"], history_path=path)
    stored = path.read_text(encoding="utf-8")
    assert "super-secret" not in stored
    assert "***" in stored
    rows = read_history(path)
    assert rows[0]["success"] is True


def test_toml_config_loads_runner_settings(tmp_path: Path) -> None:
    path = tmp_path / "runner.toml"
    path.write_text('timeout = 1.5\ncheck = false\n\n[redact]\nvalues = ["secret"]\n', encoding="utf-8")
    config = load_config(path)
    assert config.timeout == 1.5
    assert config.redact is not None
    assert "secret" not in repr(config.redact)
    with pytest.raises(CommandConfigurationError):
        load_config(tmp_path / "missing.toml")
    bad = tmp_path / "bad.toml"
    bad.write_text("widgets = 1\n", encoding="utf-8")
    with pytest.raises(CommandConfigurationError):
        load_config(bad)


def test_cli_run_which_and_history(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    history = tmp_path / "cli.jsonl"
    code = main(["run", "--history", str(history), "--", sys.executable, "-c", "print('cli-ok')"])
    captured = capsys.readouterr()
    assert code == 0
    assert "cli-ok" in captured.out
    assert "super-secret" not in history.read_text(encoding="utf-8")
    which_code = main(["which", sys.executable])
    assert which_code == 0
    assert sys.executable in capsys.readouterr().out
    history_code = main(["history", str(history)])
    assert history_code == 0
    assert "SUCCESS" in capsys.readouterr().out


def test_status_formatting_stays_plain_without_optional_libraries() -> None:
    result = run(_py("print('plain')"))
    text = format_status(result)
    assert "SUCCESS" in text
    assert format_rss(2048).endswith(("B", "KiB"))


def test_runner_pipeline() -> None:
    runner = CommandRunner()
    results = runner.run_pipeline([_py("print('ab')"), _py("import sys; print(sys.stdin.read().strip()[::-1])")])
    assert isinstance(results[1].stdout, str)
    assert results[1].stdout.strip() == "ba"
