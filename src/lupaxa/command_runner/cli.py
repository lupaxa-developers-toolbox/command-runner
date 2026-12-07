"""Companion command-line interface.

The CLI runs one command, finds an executable, or prints a history file.
It is not a shell. Arguments after ``run`` are the command and its
arguments, and they are not joined into a shell command unless ``--shell``
is set. With ``--shell``, pass one string.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Mapping, Sequence
from typing import Any, cast

from lupaxa.command_runner.config import RunnerConfig
from lupaxa.command_runner.discover import which
from lupaxa.command_runner.exceptions import CommandRunnerError
from lupaxa.command_runner.history import read_history
from lupaxa.command_runner.integrate import format_status
from lupaxa.command_runner.result import CommandResult
from lupaxa.command_runner.runner import run
from lupaxa.command_runner.settings import load_config


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI and return a process exit code."""
    parser = _parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.command_name == "which":
            return _which(args.name)
        if args.command_name == "history":
            return _history(args.path)
        return _run(args)
    except CommandRunnerError as exc:
        print(str(exc), file=sys.stderr)
        return 1


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="command-runner")
    commands = parser.add_subparsers(dest="command_name", required=True)
    run_parser = commands.add_parser("run", help="Run one command")
    run_parser.add_argument("--config", help="TOML or JSON file of runner settings")
    run_parser.add_argument("--timeout", type=float, help="Seconds before the command is terminated")
    run_parser.add_argument("--cwd", help="Working directory for the child")
    run_parser.add_argument("--history", help="Append a redacted JSON result line to this file")
    run_parser.add_argument("--check", action=argparse.BooleanOptionalAction, help="Raise when the exit code is not accepted")
    run_parser.add_argument("--dry-run", action=argparse.BooleanOptionalAction, help="Validate the command without starting it")
    run_parser.add_argument("--shell", action=argparse.BooleanOptionalAction, help="Run one shell string. Sequences are rejected.")
    run_parser.add_argument("--capture", action="store_true", help="Capture output instead of streaming it")
    run_parser.add_argument("argv", nargs=argparse.REMAINDER, help="Command and arguments")
    which_parser = commands.add_parser("which", help="Print the path of an executable")
    which_parser.add_argument("name")
    history_parser = commands.add_parser("history", help="Print a redacted history file")
    history_parser.add_argument("path")
    return parser


def _run(args: argparse.Namespace) -> int:
    command = _command_args(list(args.argv))
    if not command:
        print("a command is required", file=sys.stderr)
        return 2
    config = load_config(args.config) if args.config else None
    overrides = _overrides(args)
    shell = bool(overrides.get("shell", False if config is None else config.shell))
    launched: list[str] | str = command[0] if shell and len(command) == 1 else command
    if config is None:
        result = run(launched, output_mode="capture" if args.capture else "stream", **cast(Any, overrides))
    else:
        merged = _apply(config, overrides, capture=args.capture)
        result = run(launched, **cast(Any, _public_overrides(merged)))
    if args.capture:
        _write_captured(result)
    if result.success:
        return 0
    if result.returncode is not None:
        return int(result.returncode)
    print(format_status(result), file=sys.stderr)
    return 1


def _command_args(argv: list[str]) -> list[str]:
    if argv and argv[0] == "--":
        argv = argv[1:]
    return argv


def _overrides(args: argparse.Namespace) -> dict[str, object]:
    values: dict[str, object] = {}
    if args.timeout is not None:
        values["timeout"] = args.timeout
    if args.cwd is not None:
        values["cwd"] = args.cwd
    if args.history is not None:
        values["history_path"] = args.history
    if args.check is not None:
        values["check"] = args.check
    if args.dry_run is not None:
        values["dry_run"] = args.dry_run
    if args.shell is not None:
        values["shell"] = args.shell
    return values


def _apply(config: RunnerConfig, overrides: Mapping[str, object], *, capture: bool) -> RunnerConfig:
    updates = dict(overrides)
    updates["output_mode"] = "capture" if capture else "stream"
    if "history_path" in updates:
        updates["history_path"] = updates["history_path"]
    return config.merged(updates)


def _public_overrides(config: RunnerConfig) -> dict[str, object]:
    return {
        "cwd": config.cwd,
        "env": config.env,
        "inherit_env": config.inherit_env,
        "timeout": config.timeout,
        "termination_grace": config.termination_grace,
        "check": config.check,
        "shell": config.shell,
        "dry_run": config.dry_run,
        "output_mode": config.output_mode,
        "input": config.stdin_data,
        "encoding": config.encoding,
        "errors": config.errors,
        "text": config.text,
        "success_codes": config.success_codes,
        "retry": config.retry,
        "redact": config.redact,
        "max_output_bytes": config.max_output_bytes,
        "log_output": config.log_output,
        "history_path": config.history_path,
    }


def _write_captured(result: CommandResult) -> None:
    if isinstance(result.stdout, str):
        sys.stdout.write(result.stdout)
    elif isinstance(result.stdout, bytes):
        sys.stdout.buffer.write(result.stdout)
    if isinstance(result.stderr, str):
        sys.stderr.write(result.stderr)
    elif isinstance(result.stderr, bytes):
        sys.stderr.buffer.write(result.stderr)


def _which(name: str) -> int:
    found = which(name)
    if found is None:
        print(f"not found: {name}", file=sys.stderr)
        return 1
    print(found)
    return 0


def _history(path: str) -> int:
    from pathlib import Path

    for row in read_history(Path(path)):
        status = row.get("status", "")
        command = row.get("command", "")
        print(f"{status} {command}")
    return 0
