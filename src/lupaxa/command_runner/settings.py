"""Load runner settings from a TOML or JSON file.

The file can set values that are data: timeouts, environment, redaction,
and retry counts. Callbacks, loggers, hooks, backends, and metrics stay in
code because they are not serialisable values.
"""

from __future__ import annotations

import json
import tomllib
from collections.abc import Mapping
from pathlib import Path

from lupaxa.command_runner.config import RunnerConfig, build_config
from lupaxa.command_runner.exceptions import CommandConfigurationError
from lupaxa.command_runner.redaction import RedactionPolicy
from lupaxa.command_runner.retry import RetryPolicy

_TOP_LEVEL = frozenset(
    {
        "cwd",
        "env",
        "inherit_env",
        "timeout",
        "termination_grace",
        "check",
        "shell",
        "dry_run",
        "output_mode",
        "input",
        "encoding",
        "errors",
        "text",
        "success_codes",
        "max_output_bytes",
        "log_output",
        "history_path",
        "retry",
        "redact",
    }
)


def load_config(path: str | Path) -> RunnerConfig:
    """Read a ``.toml`` or ``.json`` file and return a frozen config."""
    source = Path(path)
    try:
        text = source.read_text(encoding="utf-8")
    except OSError as exc:
        raise CommandConfigurationError(f"cannot read config file: {source}") from exc
    if source.suffix.lower() == ".json":
        loaded = json.loads(text)
    elif source.suffix.lower() == ".toml":
        loaded = tomllib.loads(text)
    else:
        raise CommandConfigurationError("config file must be .toml or .json")
    if not isinstance(loaded, dict):
        raise CommandConfigurationError("config file must contain an object")
    return config_from_mapping(loaded)


def config_from_mapping(loaded: Mapping[str, object]) -> RunnerConfig:
    """Build a config from a decoded TOML or JSON object."""
    unknown = sorted(set(loaded) - _TOP_LEVEL)
    if unknown:
        raise CommandConfigurationError(f"unknown config keys: {', '.join(unknown)}")
    retry = loaded.get("retry")
    redact = loaded.get("redact")
    env = loaded.get("env")
    success_codes = loaded.get("success_codes", (0,))
    if not isinstance(success_codes, (list, tuple)):
        raise CommandConfigurationError("success_codes must be a list of integers")
    return build_config(
        cwd=_optional_str(loaded, "cwd"),
        env=_env(env),
        inherit_env=_bool(loaded, "inherit_env", True),
        timeout=_optional_float(loaded, "timeout"),
        termination_grace=_float(loaded, "termination_grace", 2.0),
        check=_bool(loaded, "check", False),
        shell=_bool(loaded, "shell", False),
        dry_run=_bool(loaded, "dry_run", False),
        output_mode=_str(loaded, "output_mode", "capture"),
        stdin_data=_optional_str(loaded, "input"),
        encoding=_str(loaded, "encoding", "utf-8"),
        errors=_str(loaded, "errors", "replace"),
        text=_bool(loaded, "text", True),
        success_codes=_integers(success_codes),
        retry=None if retry is None else _retry(retry),
        redact=None if redact is None else _redact(redact),
        max_output_bytes=_optional_int(loaded, "max_output_bytes"),
        log_output=_bool(loaded, "log_output", False),
        history_path=_optional_str(loaded, "history_path"),
    )


def _retry(value: object) -> RetryPolicy:
    if not isinstance(value, Mapping):
        raise CommandConfigurationError("retry must be a table")
    codes = value.get("retry_on_codes")
    parsed_codes: tuple[int, ...] | None
    if codes is None:
        parsed_codes = None
    elif isinstance(codes, (list, tuple)):
        parsed_codes = _integers(codes)
    else:
        raise CommandConfigurationError("retry_on_codes must be a list of integers")
    return RetryPolicy(
        attempts=int(value.get("attempts", 1)),
        delay=float(value.get("delay", 0.0)),
        backoff=float(value.get("backoff", 1.0)),
        max_delay=None if value.get("max_delay") is None else float(value["max_delay"]),
        jitter=float(value.get("jitter", 0.0)),
        retry_on_codes=parsed_codes,
    )


def _redact(value: object) -> RedactionPolicy:
    if not isinstance(value, Mapping):
        raise CommandConfigurationError("redact must be a table")
    return RedactionPolicy(
        values=_strings(value.get("values", ())),
        positions=_integers(value.get("positions", ())),
        options=_strings(value.get("options", ())),
        env_names=_strings(value.get("env_names", ())),
    )


def _env(value: object) -> dict[str, str | None] | None:
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise CommandConfigurationError("env must be a table")
    env: dict[str, str | None] = {}
    for key, item in value.items():
        if not isinstance(key, str):
            raise CommandConfigurationError("environment names must be strings")
        if item is not None and not isinstance(item, str):
            raise CommandConfigurationError(f"environment value for {key} must be a string or null")
        env[key] = item
    return env


def _integers(value: object) -> tuple[int, ...]:
    codes: list[int] = []
    for item in _sequence(value):
        if isinstance(item, bool) or not isinstance(item, int):
            raise CommandConfigurationError("expected a list of integers")
        codes.append(item)
    return tuple(codes)


def _strings(value: object) -> tuple[str, ...]:
    return tuple(str(item) for item in _sequence(value))


def _sequence(value: object) -> tuple[object, ...] | list[object]:
    if isinstance(value, (list, tuple)):
        return value
    raise CommandConfigurationError("expected a list")


def _bool(loaded: Mapping[str, object], key: str, default: bool) -> bool:
    value = loaded.get(key, default)
    if not isinstance(value, bool):
        raise CommandConfigurationError(f"{key} must be a boolean")
    return value


def _str(loaded: Mapping[str, object], key: str, default: str) -> str:
    value = loaded.get(key, default)
    if not isinstance(value, str):
        raise CommandConfigurationError(f"{key} must be a string")
    return value


def _optional_str(loaded: Mapping[str, object], key: str) -> str | None:
    if key not in loaded or loaded[key] is None:
        return None
    value = loaded[key]
    if not isinstance(value, str):
        raise CommandConfigurationError(f"{key} must be a string")
    return value


def _float(loaded: Mapping[str, object], key: str, default: float) -> float:
    value = loaded.get(key, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise CommandConfigurationError(f"{key} must be a number")
    return float(value)


def _optional_float(loaded: Mapping[str, object], key: str) -> float | None:
    if key not in loaded or loaded[key] is None:
        return None
    value = loaded[key]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise CommandConfigurationError(f"{key} must be a number")
    return float(value)


def _optional_int(loaded: Mapping[str, object], key: str) -> int | None:
    if key not in loaded or loaded[key] is None:
        return None
    value = loaded[key]
    if isinstance(value, bool) or not isinstance(value, int):
        raise CommandConfigurationError(f"{key} must be an integer")
    return value
