"""Further coverage for config files, the CLI, hooks, and history."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from lupaxa.command_runner import CommandCallbackError, CommandConfigurationError, CommandRunner, ExecutionHooks, ResourceUsage, format_resources, load_config, read_history, run, run_pipeline
from lupaxa.command_runner.cli import main
from lupaxa.command_runner.settings import config_from_mapping


def _py(script: str) -> list[str]:
    return [sys.executable, "-c", script]


def test_json_config_and_rejected_values(tmp_path: Path) -> None:
    path = tmp_path / "runner.json"
    payload = {"timeout": 2, "inherit_env": False, "env": {"A": "b", "C": None}, "retry": {"attempts": 2, "delay": 0, "retry_on_codes": []}, "history_path": "runs.jsonl"}
    path.write_text(json.dumps(payload), encoding="utf-8")
    config = load_config(path)
    assert config.timeout == 2
    assert config.inherit_env is False
    assert config.env == {"A": "b", "C": None}
    assert config.retry is not None
    assert config.retry.attempts == 2
    assert config.history_path == Path("runs.jsonl")
    text = tmp_path / "notes.txt"
    text.write_text("timeout = 1\n", encoding="utf-8")
    with pytest.raises(CommandConfigurationError):
        load_config(text)
    array = tmp_path / "array.json"
    array.write_text("[]", encoding="utf-8")
    with pytest.raises(CommandConfigurationError):
        load_config(array)
    for payload in (
        {"success_codes": "no"},
        {"retry": "no"},
        {"retry": {"retry_on_codes": "no"}},
        {"redact": "no"},
        {"redact": {"values": "no"}},
        {"env": "no"},
        {"env": {"A": 1}},
        {"check": "yes"},
        {"timeout": "slow"},
        {"cwd": 1},
        {"max_output_bytes": True},
    ):
        with pytest.raises(CommandConfigurationError):
            config_from_mapping(payload)


def test_hook_and_timeout_callbacks() -> None:
    def boom(_command: object) -> None:
        raise RuntimeError("no")

    with pytest.raises(CommandCallbackError):
        run(_py("print('x')"), hooks=ExecutionHooks(on_start=boom))
    seen: list[bool] = []
    result = run(_py("import time; time.sleep(30)"), timeout=0.2, termination_grace=0.1, hooks=ExecutionHooks(on_timeout=lambda item: seen.append(item.timed_out)))
    assert result.timed_out is True
    assert seen == [True]


def test_history_errors_and_dry_run_pipeline(tmp_path: Path) -> None:
    missing = tmp_path / "absent.jsonl"
    assert read_history(missing) == ()
    broken = tmp_path / "broken.jsonl"
    broken.write_text("[]\n", encoding="utf-8")
    with pytest.raises(CommandConfigurationError):
        read_history(broken)
    invalid = tmp_path / "invalid.jsonl"
    invalid.write_text("{not json}\n", encoding="utf-8")
    with pytest.raises(CommandConfigurationError):
        read_history(invalid)
    results = run_pipeline([_py("print('a')"), _py("print('b')")], dry_run=True)
    assert len(results) == 2
    assert all(item.dry_run for item in results)
    assert "unknown" in format_resources(ResourceUsage())


def test_cli_config_shell_and_missing_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    config = tmp_path / "cli.toml"
    config.write_text("check = false\n", encoding="utf-8")
    code = main(["run", "--config", str(config), "--capture", "--cwd", str(tmp_path), "--timeout", "5", "--", sys.executable, "-c", "print('from-config')"])
    assert code == 0
    assert "from-config" in capsys.readouterr().out
    dry = main(["run", "--dry-run", "--", sys.executable, "-c", "print('no')"])
    assert dry == 1
    assert main(["run"]) == 2
    assert main(["which", "command-runner-missing-zz"]) == 1
    assert "not found" in capsys.readouterr().err
    shell = main(["run", "--shell", "--capture", "--", f"{sys.executable} -c 'print(123)'"])
    assert shell == 0
    assert "123" in capsys.readouterr().out


def test_runner_start_and_module_entry() -> None:
    runner = CommandRunner(termination_grace=0.1)
    handle = runner.start(_py("import time; time.sleep(30)"))
    handle.terminate()
    assert handle.wait(timeout=5).status.name == "CANCELLED"
    import lupaxa.command_runner.__main__ as entry

    assert entry.main is main


def test_background_hook_failure_is_reraised() -> None:
    from lupaxa.command_runner import start

    def boom(_command: object) -> None:
        raise RuntimeError("stop")

    handle = start(_py("print('x')"), hooks=ExecutionHooks(on_start=boom))
    with pytest.raises(CommandCallbackError):
        handle.wait(timeout=5)
