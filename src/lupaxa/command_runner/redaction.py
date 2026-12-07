"""Redact secrets from logs, exception text, and serialised results.

Redaction changes only those representations. The argument vector and
environment passed to the child process are left intact. A value that is
placed on a command line can still be read through operating-system process
inspection.
"""

from __future__ import annotations

import shlex
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from lupaxa.command_runner.exceptions import CommandConfigurationError

REDACTED = "***"


@dataclass(frozen=True)
class RedactionPolicy:
    """Values, argument positions, options, and environment names to hide."""

    values: tuple[str, ...] = ()
    positions: tuple[int, ...] = ()
    options: tuple[str, ...] = ()
    env_names: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        values = _strings("redact values", self.values)
        options = _strings("redact options", self.options)
        env_names = _strings("redact environment names", self.env_names)
        positions: list[int] = []
        for position in self.positions:
            if isinstance(position, bool) or not isinstance(position, int) or position < 0:
                raise CommandConfigurationError("redact positions must be integers >= 0")
            positions.append(position)
        object.__setattr__(self, "values", tuple(secret for secret in values if secret))
        object.__setattr__(self, "options", tuple(options))
        object.__setattr__(self, "env_names", tuple(env_names))
        object.__setattr__(self, "positions", tuple(positions))

    def __repr__(self) -> str:
        return f"RedactionPolicy(values={len(self.values)}, positions={self.positions}, options={self.options}, env_names={self.env_names})"

    def with_values(self, extra: Sequence[str]) -> RedactionPolicy:
        """Return a policy that also hides ``extra`` exact values."""
        added = _strings("redact values", extra)
        return RedactionPolicy(values=self.values + tuple(secret for secret in added if secret), positions=self.positions, options=self.options, env_names=self.env_names)

    def with_env(self, env: Mapping[str, str] | None) -> RedactionPolicy:
        """Hide the current values of the named environment variables."""
        if env is None or not self.env_names:
            return self
        found = tuple(env[name] for name in self.env_names if name in env and env[name])
        if not found:
            return self
        return self.with_values(found)


def combine_policy(policy: RedactionPolicy | None, values: Sequence[str]) -> RedactionPolicy | None:
    """Merge explicit values into a policy. Empty input leaves ``policy`` unchanged."""
    secrets = tuple(secret for secret in _strings("redact values", values) if secret)
    if not secrets:
        return policy
    if policy is None:
        return RedactionPolicy(values=secrets)
    return policy.with_values(secrets)


def redact_command(command: tuple[str, ...] | str, policy: RedactionPolicy | None) -> tuple[str, ...] | str:
    """Return the command with secrets removed. A string is redacted by substring."""
    if policy is None:
        return command
    if isinstance(command, str):
        return redact_text(command, policy)
    return tuple(_redact_argv(command, policy))


def redact_text(text: str, policy: RedactionPolicy | None) -> str:
    """Replace configured secret values in text."""
    if policy is None:
        return text
    redacted = text
    for secret in policy.values:
        redacted = redacted.replace(secret, REDACTED)
    return redacted


def redact_bytes(data: bytes, policy: RedactionPolicy | None) -> bytes:
    """Replace configured secret values in bytes, matching their UTF-8 form."""
    if policy is None:
        return data
    redacted = data
    token = REDACTED.encode("ascii")
    for secret in policy.values:
        try:
            encoded = secret.encode("utf-8")
        except UnicodeEncodeError:
            continue
        if encoded:
            redacted = redacted.replace(encoded, token)
    return redacted


def format_command(command: Sequence[str] | str, *, redact: RedactionPolicy | None = None) -> str:
    """Return a readable command for logs and error messages.

    The result is not an escaping or sanitisation mechanism. Do not treat it
    as safe to pass to a shell, and do not build it from untrusted input in
    order to make that input safe.
    """
    rendered = command if isinstance(command, str) else shlex.join(_as_argv(command))
    if redact is None:
        return rendered
    redacted_command = redact_command(command if isinstance(command, str) else _as_argv(command), redact)
    if isinstance(redacted_command, str):
        return redacted_command
    return shlex.join(redacted_command)


def _as_argv(command: Sequence[str]) -> tuple[str, ...]:
    if isinstance(command, str):
        raise CommandConfigurationError("format_command received a string where a sequence was expected")
    argv = tuple(command)
    if any(not isinstance(part, str) for part in argv):
        raise CommandConfigurationError("format_command arguments must be strings")
    return argv


def _redact_argv(argv: tuple[str, ...], policy: RedactionPolicy) -> list[str]:
    secrets = set(policy.values)
    positions = set(policy.positions)
    redact_next = False
    redacted: list[str] = []
    for index, arg in enumerate(argv):
        if redact_next:
            redacted.append(REDACTED)
            redact_next = False
            continue
        if index in positions or arg in secrets:
            redacted.append(REDACTED)
            continue
        option_form = _redact_option(arg, policy.options)
        if option_form is not None:
            redacted.append(option_form[0])
            redact_next = option_form[1]
            continue
        redacted.append(redact_text(arg, policy))
    return redacted


def _redact_option(arg: str, options: tuple[str, ...]) -> tuple[str, bool] | None:
    for option in options:
        if not option:
            continue
        if arg == option:
            return arg, True
        prefix = option + "="
        if arg.startswith(prefix):
            return prefix + REDACTED, False
    return None


def _strings(label: str, values: Sequence[object]) -> tuple[str, ...]:
    rendered: list[str] = []
    for value in values:
        if not isinstance(value, str):
            raise CommandConfigurationError(f"{label} must be strings")
        rendered.append(value)
    return tuple(rendered)
