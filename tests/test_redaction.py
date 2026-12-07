"""Redaction, discovery, and result serialisation."""

from __future__ import annotations

import base64
import logging
import os
import stat
import sys
from pathlib import Path

import pytest

from lupaxa.command_runner import CommandConfigurationError, CommandFailedError, CommandNotFoundError, CommandStatus, RedactionPolicy, exists, format_command, require, run, which


def _py(script: str, *args: str) -> list[str]:
    return [sys.executable, "-c", script, *args]


def test_redaction_hides_secrets_but_the_child_receives_them(caplog: pytest.LogCaptureFixture) -> None:
    token = "super-secret-token"
    script = "import sys; print(sys.argv[1]); raise SystemExit(1)"
    logger = logging.getLogger("command-runner-redaction-test")
    with caplog.at_level(logging.DEBUG, logger="command-runner-redaction-test"), pytest.raises(CommandFailedError) as caught:
        run(_py(script, token), check=True, redact_values=[token], logger=logger, log_output=True)
    assert caught.value.result is not None
    assert token in str(caught.value.result.stdout)
    assert token not in str(caught.value)
    assert token not in "".join(caught.value.result.command)
    payload = caught.value.result.to_json()
    assert token not in payload
    assert token not in caplog.text
    binary = run(_py("import sys; sys.stdout.buffer.write(sys.argv[1].encode())", token), text=False, redact_values=[token])
    dumped = binary.to_dict()
    assert isinstance(dumped["stdout"], dict)
    assert token.encode() not in base64.b64decode(str(dumped["stdout"]["base64"]))
    assert token not in binary.to_json()


def test_format_command_redacts_positions_and_options() -> None:
    policy = RedactionPolicy(values=("secret",), positions=(2,), options=("--token",))
    rendered = format_command(["tool", "--token", "secret", "--token=secret", "keep"], redact=policy)
    assert "secret" not in rendered
    assert "keep" in rendered
    assert "--token=***" in rendered
    assert format_command("echo secret", redact=RedactionPolicy(values=("secret",))) == "echo ***"
    with pytest.raises(CommandConfigurationError):
        format_command(["ok", 1])  # type: ignore[list-item]


def test_result_round_trip_uses_status_names() -> None:
    result = run(_py("print('ok')"))
    payload = result.to_dict()
    assert payload["status"] == "SUCCESS"
    assert payload["success"] is True
    assert str(payload["started_at"]).endswith("+00:00")
    assert "ok" in result.to_json()
    result.raise_for_status()


def test_failed_raise_for_status() -> None:
    result = run(_py("import sys; sys.exit(2)"))
    with pytest.raises(CommandFailedError):
        result.raise_for_status()


def test_which_exists_and_require() -> None:
    found = which(sys.executable)
    assert found is not None
    assert os.path.normcase(found) == os.path.normcase(sys.executable)
    assert exists(sys.executable) is True
    assert os.path.normcase(require(sys.executable)) == os.path.normcase(sys.executable)
    assert exists("command-runner-missing-binary-zz") is False
    assert which("") is None
    with pytest.raises(CommandNotFoundError):
        require("command-runner-missing-binary-zz")


def test_which_respects_path(tmp_path: Path) -> None:
    if sys.platform == "win32":
        binary = tmp_path / "cr-test-bin.cmd"
        binary.write_text("@echo ok\r\n", encoding="utf-8")
        name = "cr-test-bin"
    else:
        binary = tmp_path / "cr-test-bin"
        binary.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
        binary.chmod(binary.stat().st_mode | stat.S_IEXEC)
        name = binary.name
    old = os.environ.get("PATH", "")
    os.environ["PATH"] = str(tmp_path) + os.pathsep + old
    try:
        located = which(name)
        assert located is not None
        assert exists(name) is True
        assert require(name)
    finally:
        os.environ["PATH"] = old


def test_env_name_redaction(caplog: pytest.LogCaptureFixture) -> None:
    script = "import os; print(os.environ['TOKEN'])"
    policy = RedactionPolicy(env_names=("TOKEN",))
    with caplog.at_level(logging.DEBUG):
        result = run(_py(script), env={"TOKEN": "env-secret"}, redact=policy, log_output=True)
    assert isinstance(result.stdout, str)
    assert "env-secret" in result.stdout
    assert "env-secret" not in result.to_json()
    assert "env-secret" not in caplog.text
    assert result.status is CommandStatus.SUCCESS
